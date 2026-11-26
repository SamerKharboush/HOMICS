"""Pathway / TF activity from the DE statistic (ticket 10).

PROGENy pathway activity and CollecTRI TF activity use decoupler ULM/MLM on a
signed DE statistic (``sign(log2FC) * -log10(pvalue)``). GSEApy prerank uses the
same ranking. Resource files are cached under ``data/resources/`` and every
output row records the resource version or retrieval date. Unit tests pass tiny
inline networks, so they stay offline.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.stats import t as t_dist

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "scrna" / "pathways.yaml"
DEFAULT_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "pathway_activity.csv"
OUTPUT_COLUMNS = [
    "cell_type", "contrast", "source_type", "source", "score", "pvalue", "padj",
    "resource_version", "run_id",
]
logger = logging.getLogger(__name__)


def load_activity_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def de_statistic(de: pd.DataFrame, column: str = "pvalue") -> pd.Series:
    """Signed -log10(p) indexed by gene: direction from log2FC, strength from p."""
    p = pd.to_numeric(de[column], errors="coerce").clip(lower=1e-300)
    lfc = pd.to_numeric(de["log2FC"], errors="coerce").fillna(0.0)
    stat = np.sign(lfc) * (-np.log10(p))
    stat.index = de["gene"].astype(str).to_numpy()
    return stat


def _bh(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, dtype=float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order] * n / np.arange(1, n + 1)
    out = np.minimum.accumulate(ranked[::-1])[::-1]
    result = np.empty(n, dtype=float)
    result[order] = np.clip(out, 0, 1)
    return result


def decoupler_activity(
    stat: pd.Series,
    net: pd.DataFrame,
    method: str = "ulm",
    tmin: int = 5,
) -> pd.DataFrame:
    """Run one decoupler method on a single signed statistic vector.

    Returns score, pvalue (Student t on the ULM statistic) and BH padj.
    """
    import decoupler as dc

    net = net.dropna(subset=["source", "target"]).copy()
    if {"source", "target"} - set(net.columns):
        raise ValueError("network must have source and target columns")
    if "weight" not in net:
        net["weight"] = 1.0
    if net.empty or stat.empty:
        return pd.DataFrame(columns=["source", "score", "pvalue", "padj"])
    matrix = pd.DataFrame([stat.reindex(net["target"].unique()).fillna(0.0).to_numpy()],
                          columns=net["target"].unique())
    fn = dc.mt.ulm if method == "ulm" else dc.mt.mlm if method == "mlm" else None
    if fn is None:
        raise ValueError(f"unknown decoupler method: {method}")
    score_df, padj_df = fn(matrix, net, tmin=tmin, raw=False)
    score = score_df.iloc[0]
    padj = padj_df.iloc[0]
    n_targets = net.groupby("source", observed=True)["target"].nunique()
    pvalue = {
        src: float(2 * t_dist.sf(abs(float(score[src])), max(int(n_targets[src]) - 2, 1)))
        for src in score.index
    }
    return pd.DataFrame(
        {
            "source": score.index.astype(str),
            "score": score.to_numpy(dtype=float),
            "pvalue": [pvalue[s] for s in score.index],
            "padj": [float(padj[s]) for s in score.index],
        }
    ).reset_index(drop=True)


def _cache_path(resource_dir: Path, name: str) -> Path:
    path = resource_dir / f"{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _now() -> str:
    return datetime.now(UTC).date().isoformat()


def progeny_network(cfg: dict, resource_dir: Path) -> tuple[pd.DataFrame, str]:
    """Load cached PROGENy network or fetch via decoupler, recording the release."""
    path = _cache_path(resource_dir, "progeny_human")
    version = str(cfg["progeny"]["version"])
    if path.exists():
        logger.info("PROGENy cache hit: %s", path)
        return pd.read_csv(path), version
    import decoupler as dc

    net = dc.op.progeny(top=cfg["progeny"].get("top", 100),
                        thr_padj=cfg["progeny"].get("threshold_padj", 0.05))
    net.to_csv(path, index=False)
    return net, version


def collectri_network(cfg: dict, resource_dir: Path) -> tuple[pd.DataFrame, str]:
    """Load cached CollecTRI network or fetch via decoupler, recording the release."""
    path = _cache_path(resource_dir, "collectri_human")
    version = str(cfg["collectri"]["version"])
    if path.exists():
        logger.info("CollecTRI cache hit: %s", path)
        return pd.read_csv(path), version
    import decoupler as dc

    net = dc.op.collectri()
    net.to_csv(path, index=False)
    return net, version


def gsea_prerank(
    stat: pd.Series,
    library: str,
    gmt_path: Path,
    cfg: dict,
) -> pd.DataFrame:
    """GSEApy prerank from a cached GMT; returns NES, pvalue and BH padj."""
    import gseapy as gp

    ranked = stat.dropna().sort_values(key=abs, ascending=False)
    ranked = ranked[~ranked.index.duplicated()].sort_values(ascending=False)
    res = gp.prerank(
        rnk=ranked,
        gene_sets=str(gmt_path),
        outdir=None,
        no_plot=True,
        min_size=int(cfg.get("min_size", 15)),
        max_size=int(cfg.get("max_size", 500)),
        permutation_num=int(cfg.get("permutation_num", 100)),
        seed=int(cfg.get("seed", 123)),
        threads=int(cfg.get("threads", 1)),
        verbose=False,
    )
    out = res.res2d.reset_index().rename(
        columns={"Term": "source", "NES": "score", "FDR q-val": "padj",
                 "NOM p-val": "pvalue"}
    )
    out["pvalue"] = pd.to_numeric(out["pvalue"], errors="coerce")
    out["padj"] = pd.to_numeric(out["padj"], errors="coerce")
    return out[["source", "score", "pvalue", "padj"]]


def _gsea_library(cfg: dict, resource_dir: Path) -> tuple[Path, str]:
    import gseapy as gp

    name = str(cfg["library"])
    path = resource_dir / f"gsea_{name}.gmt"
    base = path.with_suffix("")
    version = f"{name}@{cfg.get('version', cfg.get('retrieved_at', _now()))}"
    meta_path = resource_dir / "gsea_library.json"
    if path.exists():
        logger.info("GSEA library cache hit: %s", path)
    else:
        if not base.exists():  # gseapy writes without an extension on this platform
            gp.get_library(name=name, organism=cfg.get("organism", "Human"), save=str(base))
        if base.exists():
            base.replace(path)
        else:
            raise FileNotFoundError(f"GSEApy did not write GMT for {name}: {base} or {path}")
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps(
            {"library": name, "version": version, "retrieved_at": _now()}, indent=2
        ), encoding="utf-8")
    return path, version


def pathway_activity(
    de: pd.DataFrame,
    cfg: dict,
    run_id: str,
    networks: dict[str, pd.DataFrame] | None = None,
    resource_dir: Path | None = None,
) -> pd.DataFrame:
    """Compute activity per cell type/contrast. `networks` may supply inline test nets."""
    resource_dir = Path(resource_dir or cfg.get("resource_dir", REPO_ROOT / "data" / "resources"))
    min_genes = int(cfg.get("min_genes_for_activity", 5))
    method = str(cfg.get("decoupler_method", "ulm"))
    rows: list[pd.DataFrame] = []
    net_map = networks or {}
    versions: dict[str, str] = {}

    for (cell_type, contrast), part in de.groupby(["cell_type", "contrast"], observed=True):
        stat = de_statistic(part).dropna()
        if len(stat) < min_genes:
            logger.warning("skip activity for %s/%s: only %d genes", cell_type, contrast, len(stat))
            continue
        for source_type in ("progeny", "collectri"):
            if source_type in net_map:
                net, version = net_map[source_type], f"inline-{source_type}"
            else:
                loader = progeny_network if source_type == "progeny" else collectri_network
                net, version = loader(cfg, resource_dir)
            versions[source_type] = version
            act = decoupler_activity(stat, net, method=method)
            for _, row in act.iterrows():
                rows.append(
                    {
                        "cell_type": cell_type, "contrast": contrast,
                        "source_type": source_type, "source": row["source"],
                        "score": row["score"], "pvalue": row["pvalue"], "padj": row["padj"],
                        "resource_version": version, "run_id": run_id,
                    }
                )
        gcfg = cfg.get("gsea", {})
        if gcfg.get("enabled", True):
            try:
                gmt, version = _gsea_library(gcfg, resource_dir)
                gsea = gsea_prerank(stat, gcfg["library"], gmt, gcfg)
                for _, row in gsea.iterrows():
                    rows.append(
                        {
                            "cell_type": cell_type, "contrast": contrast,
                            "source_type": "gsea", "source": row["source"],
                            "score": row["score"], "pvalue": row["pvalue"], "padj": row["padj"],
                            "resource_version": version, "run_id": run_id,
                        }
                    )
            except Exception as exc:  # noqa: BLE001 - resource offline -> record gap, no fabrication
                logger.warning("GSEA skipped for %s/%s: %s", cell_type, contrast, exc)
    return pd.DataFrame(rows, columns=OUTPUT_COLUMNS)


def write_activity(df: pd.DataFrame, cfg: dict) -> Path:
    out = Path(cfg["output"])
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    return out
