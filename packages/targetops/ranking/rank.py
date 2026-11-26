"""Evidence-tiered target ranking (ticket 11).

Tiers come from transparent rules in configs/targets/tiers.yaml. A missing
dimension is "unknown" (empty cell), never 0. The composite score is stored but
is secondary and cannot promote a candidate into a higher tier.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from targetops.ranking import evidence as ev

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "targets" / "tiers.yaml"
DEFAULT_DE = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "differential_expression.csv"
DEFAULT_PB = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "pseudobulk_counts.parquet"
DEFAULT_PW = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "pathway_activity.csv"
DEFAULT_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "target_candidates.csv"
DEFAULT_GRAPH = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "evidence_graph.json"
OUTPUT_COLUMNS = [
    "gene", "cell_type", "contrast", "replicate_in", "lineage_specific", "tier",
    "composite_score", "log2FC", "padj",
    "CI low", "CI high", "malignant_specificity_log2", "patient_consistency",
    "pathway_support", "tf_support", "gsea_support", "liana_support",
    "ot_tractability", "ot_genetic_association", "normal_tissue_safety", "literature_count",
    "evidence_sources", "run_id",
]
logger = logging.getLogger(__name__)


def load_tier_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _unknown(value: object) -> bool:
    if value is None or isinstance(value, float) and np.isnan(value):
        return True
    return not isinstance(value, (list, dict, np.ndarray)) and str(value).strip() == ""


def load_networks(cfg: dict) -> dict[str, pd.DataFrame]:
    """Load cached PROGENy/CollecTRI/GMT resources for evidence support mapping."""
    from targetops.pathways import activity as pa

    resource_dir = Path(cfg.get("cache_dir", REPO_ROOT / "data" / "resources"))
    pcfg = pa.load_activity_config()
    nets: dict[str, pd.DataFrame] = {}
    for key, loader in (("progeny", pa.progeny_network), ("collectri", pa.collectri_network)):
        try:
            net, _ = loader(pcfg, resource_dir)
            nets[key] = net
        except Exception as exc:  # noqa: BLE001 - optional evidence, never invent support
            logger.warning("%s network unavailable: %s", key, exc)
    try:
        gmt, _ = pa._gsea_library(pcfg["gsea"], resource_dir)
        pairs = []
        for line in gmt.read_text(encoding="utf-8").splitlines():
            term, genes = line.split("\t", 1)
            pairs.extend((gene, term) for gene in genes.split("\t"))
        nets["gsea"] = pd.DataFrame(pairs, columns=["gene", "source"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("GSEA GMT unavailable: %s", exc)
    return nets


def liana_support(cfg: dict) -> str | None:
    """Optional LIANA+ dimension; clean skip when the package is unavailable."""
    if not cfg.get("liana", {}).get("enabled", False):
        return None
    try:
        import liana  # noqa: F401
    except ImportError:
        logger.warning("LIANA+ not installed; cell-cell communication dimension = unknown")
        return None
    # v0.1 has no single-cell object in this process; never invent a score.
    return None


def _normalise_expr(long: pd.DataFrame, genes: set[str]) -> pd.DataFrame:
    """log2(CPM+1) per patient x cell_type x gene; depth uses all genes."""
    total = long.groupby(["patient_id", "cell_type"], observed=True)["total_counts"].sum()
    sub = long[long["gene"].isin(genes)].copy()
    depth = pd.Series(
        pd.MultiIndex.from_frame(sub[["patient_id", "cell_type"]]).map(total),
        index=sub.index,
    )
    sub["cpm"] = sub["total_counts"] / np.maximum(depth.to_numpy(dtype=float), 1.0) * 1e6
    sub["expr"] = np.log2(sub["cpm"] + 1.0)
    return sub


def specificity_and_consistency(
    pb: pd.DataFrame,
    genes: set[str],
    compartments: dict[str, list[str]],
    excluded: set[str],
    directions: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per-gene malignant specificity and per-(gene, compartment) patient consistency."""
    target = "malignant"
    allowed = {c for members in compartments.values() for c in members} | {target}
    long = pb[pb["cell_type"].isin(allowed - excluded)]
    if long.empty:
        return pd.DataFrame(columns=["gene", "malignant_specificity_log2"]), pd.DataFrame(
            columns=["gene", "cell_type", "patient_consistency"]
        )
    expr = _normalise_expr(long, genes)
    mal = expr[expr["cell_type"] == target]
    non = expr[expr["cell_type"] != target]
    spec = (mal.groupby("gene", observed=True)["expr"].mean()
            - non.groupby("gene", observed=True)["expr"].mean()) \
        .rename("malignant_specificity_log2").reset_index()

    per_patient_gene = (
        expr.groupby(["patient_id", "cell_type", "gene"], observed=True)["expr"].mean()
        .reset_index()
    )
    pivot = per_patient_gene.pivot_table(
        index=["patient_id", "gene"], columns="cell_type", values="expr"
    )
    cons_rows: list[dict] = []
    dir_map = {
        (str(r.gene), str(r.cell_type)): float(r.log2FC)
        for r in directions[["gene", "cell_type", "log2FC"]].itertuples(index=False)
    }
    for name, members in compartments.items():
        if set(members) & excluded or target not in pivot.columns:
            continue
        present = [c for c in members if c in pivot.columns]
        if not present:
            continue
        delta = (pivot[target] - pivot[present].mean(axis=1)).rename("delta")
        valid = delta.dropna().reset_index()
        if valid.empty:
            continue
        for gene, part in valid.groupby("gene", observed=True):
            expected = dir_map.get((str(gene), name))
            if expected is None or expected == 0:
                continue
            sign = 1.0 if expected > 0 else -1.0
            matching = float((np.sign(part["delta"]) == sign).mean())
            cons_rows.append({"gene": gene, "cell_type": name, "patient_consistency": matching})
    return spec, pd.DataFrame(cons_rows, columns=["gene", "cell_type", "patient_consistency"])


def _pathway_support(
    path: pd.DataFrame,
    networks: dict[str, pd.DataFrame],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Map significant pathways/TFs/GSEA terms back to their member genes."""
    result: dict[str, dict[str, list[float]]] = {"pathway": {}, "tf": {}, "gsea": {}}
    for source_type, bucket, gene_col in (
        ("progeny", "pathway", "target"),
        ("collectri", "tf", "target"),
    ):
        net = networks.get(source_type)
        if net is None or net.empty:
            continue
        threshold = 0.05
        sig_sources = set(
            path.loc[(path["source_type"] == source_type) & (path["padj"] < threshold), "source"]
            .astype(str)
        )
        pairs = net[[gene_col, "source"]].drop_duplicates().itertuples(index=False, name=None)
        for gene, src in pairs:
            if str(src) in sig_sources:
                result[bucket].setdefault(str(gene), []).append(1.0)
    gmt = networks.get("gsea")
    if gmt is not None and not gmt.empty:
        sig_sources = set(
            path.loc[(path["source_type"] == "gsea") & (path["padj"] < 0.25), "source"].astype(str)
        )
        pairs = gmt[["gene", "source"]].drop_duplicates().itertuples(index=False, name=None)
        for gene, term in pairs:
            if str(term) in sig_sources:
                result["gsea"].setdefault(str(gene), []).append(1.0)
    frames = []
    for bucket in ("pathway", "tf", "gsea"):
        frames.append(pd.DataFrame(
            [{"gene": g, f"{bucket}_support": len(v)} for g, v in result[bucket].items()],
            columns=["gene", f"{bucket}_support"],
        ))
    return frames[0], frames[1], frames[2]


def _tier(row: pd.Series, rules: dict) -> str:
    """Evaluate rules in order T1, T2, T3. Unknown never satisfies a requirement."""
    de_fdr = row.get("padj", np.nan)
    ci_low, ci_high = row.get("CI low"), row.get("CI high")
    ci_ok = not _unknown(ci_low) and not _unknown(ci_high) \
        and float(ci_low) * float(ci_high) > 0
    spec, cons = row.get("malignant_specificity_log2"), row.get("patient_consistency")
    pathway_ok = not _unknown(row.get("pathway_support")) and float(row["pathway_support"]) > 0
    tf_ok = not _unknown(row.get("tf_support")) and float(row["tf_support"]) > 0
    gsea_ok = not _unknown(row.get("gsea_support")) and float(row["gsea_support"]) > 0
    tract_ok = not _unknown(row.get("ot_tractability")) and bool(row["ot_tractability"])
    genetic_ok = not _unknown(row.get("ot_genetic_association"))
    supports = sum([pathway_ok, tf_ok, gsea_ok, tract_ok, genetic_ok])

    def fdr_ok(limit: float) -> bool:
        return not _unknown(de_fdr) and float(de_fdr) < limit

    t1 = rules.get("T1", {}).get("rules", {})
    if t1:
        safe = row.get("normal_tissue_safety") in {"high", "medium"}
        rep = row.get("replicate_in")
        replicated = not _unknown(rep) and str(rep).strip() != ""
        lineage = row.get("lineage_specific")
        lineage_ok = not _unknown(lineage) and str(lineage).strip().lower() == "true"
        ok = (
            fdr_ok(float(t1.get("de_fdr_max", 0.05)))
            and ci_ok
            and not _unknown(spec) and float(spec) >= float(t1.get("min_specificity_log2", 1.0))
            and not _unknown(cons) and float(cons) >= float(t1.get("min_patient_consistency", 0.7))
            and (not t1.get("require_pathway_support", True) or pathway_ok or tf_ok)
            and (not t1.get("require_tractability", True) or tract_ok)
            and (not t1.get("require_genetic_association", True) or genetic_ok)
            and (not t1.get("require_normal_safety", True) or safe)
            and (not t1.get("require_replication", True) or replicated)
            and (not t1.get("require_lineage_specificity", True) or lineage_ok)
        )
        if ok:
            return "T1"
    t2 = rules.get("T2", {}).get("rules", {})
    if t2:
        ok = (
            fdr_ok(float(t2.get("de_fdr_max", 0.05)))
            and ci_ok
            and not _unknown(spec) and float(spec) >= float(t2.get("min_specificity_log2", 0.5))
            and not _unknown(cons) and float(cons) >= float(t2.get("min_patient_consistency", 0.6))
            and supports >= int(t2.get("min_support_dimensions", 1))
        )
        if ok:
            return "T2"
    return "T3"


def _composite(row: pd.Series, weights: dict) -> float:
    def num(value: object, scale: float = 1.0) -> float:
        return 0.0 if _unknown(value) else min(float(value) / scale, 1.0)

    fdr = row.get("padj")
    de_score = -np.log10(max(float(fdr), 1e-300)) / 5 if not _unknown(fdr) else 0.0
    return round(
        weights.get("de", 0) * min(de_score, 1.0)
        + weights.get("specificity", 0) * num(row.get("malignant_specificity_log2"), 2)
        + weights.get("consistency", 0) * num(row.get("patient_consistency"))
        + weights.get("pathway", 0) * num(row.get("pathway_support"), 3)
        + weights.get("tractability", 0) * (0.0 if _unknown(row.get("ot_tractability"))
                                             else float(bool(row["ot_tractability"])))
        + weights.get("genetic", 0) * num(row.get("ot_genetic_association"), 0.5),
        4,
    )


def rank_candidates(
    de: pd.DataFrame,
    pb: pd.DataFrame,
    pathway: pd.DataFrame,
    cfg: dict,
    run_id: str,
    networks: dict[str, pd.DataFrame] | None = None,
    external: dict | None = None,
    cohort: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Build candidates from significant DE rows and attach evidence dimensions."""
    networks = networks or {}
    external = external or {}
    de_cfg = yaml.safe_load((REPO_ROOT / "configs" / "scrna" / "de.yaml").read_text("utf-8"))
    compartments = de_cfg.get("compartments", {})
    excluded = set(de_cfg.get("excluded_cell_types", []))
    top_n = int(cfg.get("top_per_cell_type", 12))

    # Targets must be higher in malignant cells than in the compared compartment;
    # genes higher in the control compartment are that compartment's markers.
    sig = de[(de["padj"] < 0.05) & (de["CI low"] > 0) & (de["log2FC"] > 0)].copy()
    sig["rank"] = sig["log2FC"] * (-np.log10(sig["padj"].clip(lower=1e-300)))
    picked = (
        sig.sort_values("rank", ascending=False)
        .groupby("cell_type", observed=True, group_keys=False)
        .head(top_n)
        .reset_index(drop=True)
    )
    genes = set(picked["gene"].astype(str))
    spec, cons = specificity_and_consistency(pb, genes, compartments, excluded, picked)
    pw, tf, gsea = _pathway_support(pathway, networks)
    liana = liana_support(cfg)

    cache_dir = Path(cfg.get("cache_dir", REPO_ROOT / "data" / "resources"))
    ot_targets = external.get("ot_targets") or ev.open_targets_hcc_targets(cfg, cache_dir) or {}
    rows: list[dict] = []
    for _, row in picked.iterrows():
        gene = str(row["gene"])
        ot_hit = ot_targets.get(gene, {})
        ensembl_id = str(ot_hit.get("ensembl_id", ""))
        ot = external.get("tractability", {}).get(gene) or ev.open_targets_tractability(
            gene, ensembl_id, cfg, cache_dir
        )
        nt = external.get("normal_tissue", {}).get(gene) or ev.normal_tissue_safety(
            gene, ensembl_id, cfg, cache_dir
        )
        literature = external.get("literature", {}).get(gene) or ev.literature_count(
            gene, cfg, cache_dir
        )
        tract = any(f.get("value") for f in ot.get("tractability", [])) if ot else None
        sources = ["pseudobulk_counts.parquet", "differential_expression.csv"]
        if not pathway.empty:
            sources.append("pathway_activity.csv")
        if ot:
            sources.append("OpenTargets")
        if nt:
            sources.append("HPA")
        if literature is not None:
            sources.append("PubMed")
        rows.append(
            {
                "gene": gene,
                "cell_type": row["cell_type"],
                "contrast": row["contrast"],
                "replicate_in": row.get("replicate_in", ""),
                "lineage_specific": None,  # set by validation (ticket 12); unknown until then
                "tier": "T3",
                "composite_score": 0.0,
                "log2FC": row["log2FC"],
                "padj": row["padj"],
                "CI low": row["CI low"],
                "CI high": row["CI high"],
                "liana_support": liana,
                "ot_tractability": tract,
                "ot_genetic_association": ot_hit.get("score"),
                "normal_tissue_safety": (nt or {}).get("safety"),
                "literature_count": literature,
                "evidence_sources": ";".join(sources),
                "run_id": run_id,
            }
        )
    cand = pd.DataFrame(rows)
    if cand.empty:
        graph = ev.build_evidence_graph(
            cand, de, pathway,
            cohort if cohort is not None else pd.DataFrame(columns=["patient_id"]),
            run_id, cfg, pseudobulk=pb,
        )
        return cand, graph
    cand = cand.merge(spec, on="gene", how="left").merge(
        cons, on=["gene", "cell_type"], how="left", suffixes=("", "_dup")
    )
    if "patient_consistency_dup" in cand:
        cand["patient_consistency"] = cand["patient_consistency_dup"]
        cand = cand.drop(columns=["patient_consistency_dup"])
    for frame in (pw, tf, gsea):
        cand = cand.merge(frame, on="gene", how="left")
    for col in OUTPUT_COLUMNS:
        if col not in cand.columns:
            cand[col] = None
    for col in ("malignant_specificity_log2", "patient_consistency", "pathway_support",
                "tf_support", "gsea_support"):
        cand[col] = cand[col].astype(object).where(cand[col].notna(), None)
    cand["tier"] = cand.apply(lambda r: _tier(r, cfg.get("tiers", {})), axis=1)
    cand["composite_score"] = cand.apply(lambda r: _composite(r, cfg.get("weights", {})), axis=1)
    cand = cand.sort_values(
        ["tier", "composite_score"], ascending=[True, False]
    ).reset_index(drop=True)
    graph = ev.build_evidence_graph(
        cand, de, pathway,
        cohort if cohort is not None else pd.DataFrame(columns=["patient_id"]),
        run_id, cfg,
    )
    return cand[OUTPUT_COLUMNS], graph


def write_candidates(cand: pd.DataFrame, graph: dict, cfg: dict) -> tuple[Path, Path]:
    out = Path(cfg.get("candidates_output", DEFAULT_OUT))
    graph_out = Path(cfg.get("graph_output", DEFAULT_GRAPH))
    out.parent.mkdir(parents=True, exist_ok=True)
    cand.to_csv(out, index=False)
    graph_out.write_text(json.dumps(graph, indent=2, sort_keys=True), encoding="utf-8")
    return out, graph_out
