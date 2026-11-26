"""Patient-aware pseudobulk differential expression (ticket 09).

GSE151530 is tumour-only, so the primary contrast is malignant cells versus each
non-malignant compartment within the same patient: pseudobulk aggregated by
patient, design ``~ patient_id + condition``. Cells are never replicates.

Two modes are supported:
- ``compartment``: malignant vs a named compartment (discovery cohort).
- ``validation``: the same contrast plus a lineage-matched tumour vs adjacent
  hepatocyte contrast (independent validation cohort GSE326201).

Every contrast is logged; contrasts with fewer than the configured number of
patients in either group are skipped with an explicit reason.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from pydeseq2.dds import DeseqDataSet
from pydeseq2.ds import DeseqStats

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "scrna" / "de.yaml"
DEFAULT_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "differential_expression.csv"
OUTPUT_COLUMNS = [
    "cell_type", "gene", "log2FC", "lfcSE", "CI low", "CI high", "pvalue", "padj",
    "n_patients", "design", "contrast", "replicate_in", "run_id",
]
logger = logging.getLogger(__name__)


def load_de_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _pivot_counts(
    long: pd.DataFrame,
    patient_group: str,
    keep_genes: set[str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Long pseudobulk -> (genes x patients counts, patient metadata).

    Multiple biopsies from one patient are summed within the same group, so the
    statistical unit is always patient_id, never sample or cell.
    """
    required = {"patient_id", "cell_type", "gene", "total_counts"}
    missing = required - set(long.columns)
    if missing:
        raise ValueError(f"pseudobulk missing columns: {sorted(missing)}")
    df = long[long["cell_type"].notna() & long["gene"].notna()]
    if keep_genes is not None:
        df = df[df["gene"].isin(keep_genes)]
    grouped = (
        df.groupby(["patient_id", patient_group, "gene"], observed=True)["total_counts"]
        .sum()
        .unstack("gene")
        .fillna(0.0)
    )
    flat = grouped.index.to_frame(index=False)
    sample_ids = [
        f"{patient}|{group}" for patient, group in zip(flat["patient_id"], flat[patient_group],
                                                        strict=True)
    ]
    meta = flat[["patient_id"]].copy()
    meta["condition"] = flat[patient_group].astype(str)
    meta.index = pd.Index(sample_ids, name="sample_id")
    counts = grouped.T
    counts.columns = meta.index
    return counts, meta


def _gene_filter(counts: pd.DataFrame, min_samples: int, min_total: float) -> list[str]:
    keep = (counts >= 1).sum(axis=1) >= min_samples
    keep &= counts.sum(axis=1) >= min_total
    return counts.index[keep].tolist()


def _fit_one(
    counts: pd.DataFrame,
    meta: pd.DataFrame,
    cell_type: str,
    contrast: str,
    design: str,
    cfg: dict,
    run_id: str,
) -> pd.DataFrame:
    """Fit PyDESeq2 for one contrast and return tidy rows."""
    if set(meta.columns) != {"patient_id", "condition"}:
        raise ValueError("meta must contain exactly patient_id and condition")
    cds = DeseqDataSet(
        counts=counts.T,  # PyDESeq2 wants samples x genes
        metadata=meta,
        design=design,
        refit_cooks=False,
        fit_type=cfg.get("fit_type", "parametric"),
        low_memory=True,
        quiet=True,
        n_cpus=int(cfg.get("n_cpus", 1)),
    )
    cds.deseq2()
    stats = DeseqStats(
        cds,
        contrast=["condition", "case", "control"],
        alpha=float(cfg.get("alpha", 0.05)),
        cooks_filter=bool(cfg.get("cooks_filter", False)),
        independent_filter=bool(cfg.get("independent_filter", True)),
        quiet=True,
        n_cpus=int(cfg.get("n_cpus", 1)),
    )
    stats.summary()
    res = stats.results_df.copy()
    out = pd.DataFrame(
        {
            "cell_type": cell_type,
            "gene": res.index.astype(str),
            "log2FC": res["log2FoldChange"].to_numpy(dtype=float),
            "lfcSE": res["lfcSE"].to_numpy(dtype=float),
            "pvalue": res["pvalue"].to_numpy(dtype=float),
            "padj": res["padj"].to_numpy(dtype=float),
            "n_patients": int(meta["patient_id"].nunique()),
            "design": design,
            "contrast": contrast,
            "replicate_in": "",
            "run_id": run_id,
        }
    )
    out["CI low"] = out["log2FC"] - 1.96 * out["lfcSE"]
    out["CI high"] = out["log2FC"] + 1.96 * out["lfcSE"]
    return out[OUTPUT_COLUMNS]


def _paired_meta(meta: pd.DataFrame, target: str, control: str) -> pd.DataFrame | None:
    """Keep only patients with both groups; condition=case/control for formulaic."""
    by_patient = (
        meta.assign(_group=np.where(meta["condition"].eq(target), "case", "control"))
        .groupby("patient_id", observed=True)["_group"]
        .nunique()
    )
    paired = set(by_patient[by_patient == 2].index)
    sub = meta[meta["patient_id"].isin(paired)].copy()
    if sub.empty:
        return None
    sub["condition"] = np.where(sub["condition"].eq(target), "case", "control")
    return sub.drop_duplicates(["patient_id", "condition"])


def differential_expression(
    long: pd.DataFrame,
    cfg: dict,
    run_id: str,
    mode: str = "compartment",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run one patient-paired model per contrast.

    ``mode="compartment"`` (discovery): malignant vs each non-malignant compartment.
    ``mode="validation"`` (GSE326201, needs a ``tissue`` column):
      a) tumour epithelium (malignant + hepatocyte cells from tumour samples) vs each
         compartment from the same tumour samples -- the discovery definition, using
         tumour-sample epithelium because few cells pass the conservative CNV call;
      b) lineage-matched: tumour epithelium vs hepatocytes from the same patient's
         adjacent non-tumour sample (cell_type ``lineage_matched``). This separates
         tumour-specific genes from hepatocyte-lineage genes.

    Returns (results, skipped) where skipped has cell_type, contrast and reason.
    """
    results: list[pd.DataFrame] = []
    skipped: list[dict] = []
    design = "~ patient_id + condition"

    def add_skip(cell_type: str, contrast: str, reason: str) -> None:
        logger.warning("skip %s (%s): %s", contrast, cell_type, reason)
        skipped.append({"cell_type": cell_type, "contrast": contrast, "reason": reason})

    def run_contrast(sub: pd.DataFrame, label: str, contrast: str, min_patients: int) -> None:
        """``sub`` carries condition in {case, control}; the unit is the patient."""
        if sub.empty:
            add_skip(label, contrast, "no cells in either group")
            return
        counts, meta = _pivot_counts(sub, "condition")
        paired = _paired_meta(meta, "case", "control")
        if paired is None:
            add_skip(label, contrast, "no patient has both groups")
            return
        n_case = int((paired["condition"] == "case").sum())
        n_control = int((paired["condition"] == "control").sum())
        if min(n_case, n_control) < min_patients:
            add_skip(label, contrast,
                     f"only {n_case} case / {n_control} control patients (need {min_patients})")
            return
        gene_set = _gene_filter(
            counts.loc[:, paired.index],
            int(cfg.get("min_samples_per_gene", 3)),
            float(cfg.get("min_gene_total_count", 10)),
        )
        fit = _fit_one(counts.loc[gene_set, paired.index], paired, label, contrast, design,
                       cfg, run_id)
        results.append(fit)
        logger.info("%s: %d genes, %d paired patients", contrast, len(fit), n_case)

    groups = cfg.get("compartments", {})
    excluded = set(cfg.get("excluded_cell_types", []))
    if mode == "compartment":
        target = cfg.get("target_group", "malignant")
        min_patients = int(cfg.get("min_patients_per_group", 3))
        for name, members in groups.items():
            contrast = f"{target}_vs_{name}"
            if set(members) & excluded:
                add_skip(name, contrast, "compartment contains excluded cell type")
                continue
            sub = long[long["cell_type"].isin([target, *members])].copy()
            sub["condition"] = np.where(sub["cell_type"].eq(target), "case", "control")
            run_contrast(sub, name, contrast, min_patients)
    elif mode == "validation":
        vcfg = cfg.get("validation", {})
        min_patients = int(vcfg.get("min_patients_per_group", 3))
        if "tissue" not in long.columns:
            add_skip("all", "validation", "pseudobulk has no tissue column")
        else:
            epi = set(vcfg.get("tumour_epithelial", ["malignant", "hepatocyte"]))
            tissue = long["tissue"].astype(str).str.lower()
            tumour = long[tissue.eq("tumour")]
            for name, members in groups.items():
                contrast = f"tumour_epithelial_vs_{name}"
                if set(members) & excluded:
                    add_skip(name, contrast, "compartment contains excluded cell type")
                    continue
                sub = tumour[tumour["cell_type"].isin(epi | set(members))].copy()
                sub["condition"] = np.where(sub["cell_type"].isin(epi), "case", "control")
                run_contrast(sub, name, contrast, min_patients)
            keep = (tissue.eq("tumour") & long["cell_type"].isin(epi)) | (
                tissue.eq("adjacent") & long["cell_type"].eq("hepatocyte")
            )
            sub = long[keep].copy()
            sub["condition"] = np.where(tissue[keep].eq("tumour"), "case", "control")
            run_contrast(sub, "lineage_matched", "tumour_epithelial_vs_adjacent_hepatocyte",
                         min_patients)
    else:
        raise ValueError(f"unknown DE mode: {mode}")

    de = pd.concat(results, ignore_index=True) if results else pd.DataFrame(columns=OUTPUT_COLUMNS)
    skip_df = pd.DataFrame(skipped, columns=["cell_type", "contrast", "reason"])
    return de[OUTPUT_COLUMNS], skip_df


def write_de(de: pd.DataFrame, skipped: pd.DataFrame, cfg: dict, mode: str = "compartment") -> Path:
    out = Path(cfg["validation"]["output"] if mode == "validation" else cfg["output"])
    out.parent.mkdir(parents=True, exist_ok=True)
    de.to_csv(out, index=False)
    skip_path = Path(cfg.get("skipped_log", out.with_name("de_skipped.csv")))
    if mode == "validation":
        skip_path = out.with_name("de_skipped.csv")
    skip_path.parent.mkdir(parents=True, exist_ok=True)
    skipped.to_csv(skip_path, index=False)
    return out
