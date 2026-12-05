"""hepato CLI — Typer entry point for the HCC Single-Cell Discovery batch.

Thin wrappers over pure functions in omicsops.*. Long/network operations print
progress via rich.
"""
from __future__ import annotations

import gc
import subprocess
import sys
from pathlib import Path

import pandas as pd
import typer
import yaml
from modelcards.card import load_model_card
from rich.console import Console
from targetops.differential import de as dff
from targetops.pathways import activity as pa
from targetops.provenance import log_run, new_run_id
from targetops.ranking import rank as rk
from targetops.ranking import validate as va

from omicsops import catalog
from omicsops.annotation import annotate as an
from omicsops.ingestion import download as dl
from omicsops.ingestion import load_gse151530 as ld
from omicsops.ingestion import load_gse326201 as lv
from omicsops.ingestion import metadata as md
from omicsops.integration import scvi as sv
from omicsops.pseudobulk import aggregate as pb
from omicsops.qc import filter_cohort as fc
from omicsops.qc import scanpy_qc as sq

app = typer.Typer(help="HepatoOmics HCC Single-Cell Discovery v0.1", no_args_is_help=True)
data_app = typer.Typer(help="Download + checksum raw data", no_args_is_help=True)
cohort_app = typer.Typer(help="Build + filter the cohort manifest", no_args_is_help=True)
qc_app = typer.Typer(help="Scanpy QC", no_args_is_help=True)
integrate_app = typer.Typer(help="Batch integration", no_args_is_help=True)
annotate_app = typer.Typer(help="Cell-type annotation", no_args_is_help=True)
pseudobulk_app = typer.Typer(help="Patient-aware pseudobulk", no_args_is_help=True)
de_app = typer.Typer(help="Differential expression", no_args_is_help=True)
pathways_app = typer.Typer(help="Pathway / TF activity", no_args_is_help=True)
rank_app = typer.Typer(help="Target ranking", no_args_is_help=True)
validate_app = typer.Typer(help="Independent validation", no_args_is_help=True)
report_app = typer.Typer(help="Research report", no_args_is_help=True)
pipeline_app = typer.Typer(help="Full v0.1 pipeline", no_args_is_help=True)
catalog_app = typer.Typer(help="Dataset catalog", no_args_is_help=True)
model_card_app = typer.Typer(help="Model cards", no_args_is_help=True)
db_app = typer.Typer(help="Database schema", no_args_is_help=True)
app.add_typer(catalog_app, name="catalog")
app.add_typer(model_card_app, name="model-card")
app.add_typer(db_app, name="db")
app.add_typer(data_app, name="data")
app.add_typer(cohort_app, name="cohort")
app.add_typer(qc_app, name="qc")
app.add_typer(integrate_app, name="integrate")
app.add_typer(annotate_app, name="annotate")
app.add_typer(pseudobulk_app, name="pseudobulk")
app.add_typer(de_app, name="de")
app.add_typer(pathways_app, name="pathways")
app.add_typer(rank_app, name="rank")
app.add_typer(validate_app, name="validate")
app.add_typer(report_app, name="report")
app.add_typer(pipeline_app, name="pipeline")
console = Console()


@catalog_app.command("validate")
def catalog_validate(
    manifest: Path = catalog.DEFAULT_MANIFEST,
    card_out: Path = catalog.REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "dataset_card.yaml",
):
    """Validate the frozen manifest against its schema and write the dataset card."""
    m = catalog.load_manifest(manifest)
    for d in m.datasets:
        flag = "verified" if d.verified else "UNVERIFIED"
        console.print(f"[bold]{d.accession}[/bold] {d.role} — {flag}")
        if not d.verified:
            console.print(f"  [yellow]{d.verification_note}[/yellow]")
    path = catalog.write_dataset_card(m, card_out)
    console.print(f"[green]manifest OK; dataset card ->[/green] {path}")


@model_card_app.command("validate")
def model_card_validate(path: Path):
    """Validate a model card against the addendum §2.2 schema; exit 1 on failure."""
    try:
        card = load_model_card(path)
    except Exception as exc:  # noqa: BLE001 - surface any failure as non-zero exit
        console.print(f"[red]invalid model card {path}:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    console.print(
        f"[green]{card.name} {card.version}[/green] engine={card.engine} "
        f"split={card.split_protocol} metrics={len(card.metrics)}"
    )


@db_app.command("init")
def db_init(
    database_url: str = typer.Option(  # noqa: B008
        None, "--database-url", help="DATABASE_URL; defaults to $DATABASE_URL or sqlite://"
    ),
):
    """Create the jobs/audit + evidence-graph schema against DATABASE_URL.

    Idempotent (create_all). This is the applied path; the reference DDL is
    ``packages/evidencegraph/migrations/0001_initial.sql``.
    """
    import os

    from apps.api.db import init_database

    url = database_url or os.environ.get("DATABASE_URL", "sqlite://")
    init_database(url)
    console.print(f"[green]schema ready[/green] {url}")


@data_app.command("download")
def data_download(
    accession: str | None = typer.Option(None, help="Single accession; default = all in manifest"),
    dry_run: bool = typer.Option(False, help="Report sizes + urls, download nothing"),
):
    """Download supplementary files with resume + SHA-256 (idempotent)."""
    m = catalog.load_manifest()
    entries = [m.by_accession(accession)] if accession else m.datasets
    entries = [e for e in entries if e is not None]
    if dry_run:
        for e in entries:
            total = sum(f.bytes or 0 for f in e.files)
            console.print(f"[bold]{e.accession}[/bold] {len(e.files)} files, {total} bytes")
            for f in e.files:
                console.print(f"  {f.name} ({f.bytes} bytes) {dl.file_url(e.accession, f.name)}")
        return

    results: list[dl.DownloadResult] = []
    for e in entries:
        for f in e.files:
            console.print(f"downloading {e.accession}/{f.name} ...")
            results.append(dl.fetch_file(e.accession, f.name))
    df = dl.update_checksums(results)
    console.print(f"[green]{len(results)} files; checksums rows={len(df)}[/green]")


@data_app.command("verify")
def data_verify():
    """Re-hash every checksummed file; exit non-zero on mismatch."""
    try:
        df = dl.verify_checksums()
    except Exception as exc:  # noqa: BLE001 - surface any failure as non-zero exit
        console.print(f"[red]verify failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    console.print(f"[green]all {len(df)} checksums verified[/green]")


@cohort_app.command("build")
def cohort_build(
    accession: str = typer.Option("GSE151530", help="Accession to build from"),
    out: Path = md.DEFAULT_OUT,
):
    """Build cohort_manifest.csv from GEO series-matrix + study Info.txt."""
    import requests

    series_url = (
        "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi"
        f"?acc={accession}&targ=gsm&form=text&view=quick"
    )
    text = requests.get(series_url, timeout=120).text
    info_path = dl.DEFAULT_RAW_DIR / accession / f"{accession}_Info.txt.gz"
    info = md.read_info_gz(info_path) if info_path.exists() else None
    if info is None:
        console.print(f"[yellow]no Info.txt at {info_path}; patient ids unavailable[/yellow]")
    cohort = md.build_cohort_manifest(accession, series_matrix_text=text, info=info)
    path = md.write_cohort_manifest(cohort, out)
    console.print(f"[green]cohort manifest ({len(cohort)} samples) ->[/green] {path}")


@cohort_app.command("filter")
def cohort_filter(
    manifest: Path = md.DEFAULT_OUT,
    out: Path = md.DEFAULT_OUT,
    report: Path = fc.DEFAULT_REPORT,
):
    """Filter cohort to HCC only; write filtered cohort + filter report."""
    import pandas as pd

    cohort = pd.read_csv(manifest)
    filters = fc.load_filters()
    kept, rep = fc.filter_cohort(cohort, filters)
    md.write_cohort_manifest(kept, out)
    fc.write_filter_report(rep, report)
    removed = int(rep["removed"].sum())
    console.print(f"[green]kept {len(kept)}, removed {removed}; report ->[/green] {report}")


@qc_app.command("run")
def qc_run(
    accession: str = typer.Option("GSE151530"),
    out_h5ad: Path = typer.Option(  # noqa: B008
        sq.DEFAULT_REPORT.parent / "qc_annotated.h5ad", help="QC'd AnnData output"
    ),
):
    """Load (backed+subsampled) -> QC -> qc_report.html + summaries + h5ad."""
    import pandas as pd

    cfg = sq.load_qc_config()
    sub = cfg.get("subsample", {})
    co = pd.read_csv(md.DEFAULT_OUT)
    hcc = co[co.diagnosis == "HCC"]["sample_id"].tolist()
    adata, log = ld.load_gse151530(
        hcc_samples=hcc,
        max_cells=sub.get("max_cells", 30000),
        seed=sub.get("seed", 0),
        fraction=sub.get("fraction"),
    )
    console.print(f"loaded {log}")
    qc = sq.run_qc(adata, accession)
    out_h5ad.parent.mkdir(parents=True, exist_ok=True)
    qc.write_h5ad(out_h5ad)
    console.print(
        f"[green]QC done: {int(qc.obs['qc_pass'].sum())}/{qc.n_obs} pass -> {out_h5ad}[/green]"
    )
    del qc, adata
    gc.collect()


@integrate_app.command("scvi")
def integrate_scvi(
    h5ad: Path = typer.Option(..., help="QC'd AnnData (.h5ad) from ticket 05"),  # noqa: B008
    accession: str = typer.Option("GSE151530"),
):
    """Train scVI (HVG+float32) -> integrated_atlas.h5ad + MLflow run."""
    import anndata as ad

    adata = ad.read_h5ad(h5ad)
    adata = adata[adata.obs["qc_pass"]].copy()
    adata.layers["counts"] = adata.X  # drop duplicated layer created by .copy()
    adata.obs["dataset"] = accession
    adata.var_names_make_unique()
    gc.collect()
    out, metrics, run_id = sv.train_scvi(adata)
    del adata, out
    gc.collect()
    console.print(f"[green]scVI done; run_id={run_id}; metrics={metrics}[/green]")


@annotate_app.command("run")
def annotate_run(
    h5ad: Path = typer.Option(..., help="Integrated AnnData (.h5ad) from ticket 06"),  # noqa: B008
    counts_h5ad: Path = typer.Option(  # noqa: B008
        None,
        help="Full-gene QC AnnData; when given, annotation and CNV use all genes for the "
        "integrated cells (the integrated atlas keeps only HVGs).",
    ),
    out_h5ad: Path = typer.Option(  # noqa: B008
        sq.DEFAULT_REPORT.parent / "annotated_atlas.h5ad",
        help="Annotated AnnData output",
    ),
):
    """Marker + CellTypist + CNV annotation -> parquet + annotated h5ad."""
    import anndata as ad

    adata = ad.read_h5ad(h5ad)
    if counts_h5ad is not None:
        full = ad.read_h5ad(counts_h5ad, backed="r")
        full = full[adata.obs_names].to_memory()
        full.obs = adata.obs.copy()
        for key in adata.obsm:
            full.obsm[key] = adata.obsm[key]
        del adata
        gc.collect()
        adata = full
    annotated, report = an.annotate(adata)
    del adata
    gc.collect()
    out_h5ad.parent.mkdir(parents=True, exist_ok=True)
    annotated.write_h5ad(out_h5ad)
    console.print(f"[green]annotation done; {report}; h5ad -> {out_h5ad}[/green]")
    del annotated
    gc.collect()


@pseudobulk_app.command("run")
def pseudobulk_run(
    h5ad: Path = typer.Option(..., help="Annotated AnnData (.h5ad) from ticket 07"),  # noqa: B008
):
    """Patient x sample x cell_type pseudobulk -> parquet."""
    import anndata as ad

    adata = ad.read_h5ad(h5ad)
    df = pb.run_pseudobulk(adata)
    del adata
    gc.collect()
    console.print(f"[green]pseudobulk rows={len(df)}[/green]")


def _mlflow_kwargs(cfg: dict) -> dict:
    ml = cfg.get("mlflow", {})
    return {"tracking_uri": ml.get("tracking_uri", "./mlruns"),
            "experiment": ml.get("experiment", "hcc-discovery-v0.1")}


@qc_app.command("validation-run")
def qc_validation_run(
    max_cells: int = typer.Option(30000, help="Cap cells (subsample per library)"),
    seed: int = typer.Option(0),
):
    """GSE326201 validation cohort: load capped 10x h5 -> QC -> validation dir."""
    out_dir = dff.REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "validation"
    adata, log = lv.load_gse326201(max_cells=max_cells, seed=seed)
    console.print(f"loaded GSE326201: {log}")
    qc = sq.run_qc(
        adata, "GSE326201",
        cells_out=out_dir / "qc_cells.parquet",
        sample_out=out_dir / "qc_sample_summary.csv",
        patient_out=out_dir / "qc_patient_summary.csv",
        report_out=out_dir / "qc_report.html",
    )
    qc.write_h5ad(out_dir / "qc_annotated.h5ad")
    console.print(f"[green]validation QC: {int(qc.obs['qc_pass'].sum())}/{qc.n_obs} pass[/green]")
    del qc, adata
    gc.collect()


@annotate_app.command("validation-run")
def annotate_validation_run():
    """Annotate the capped GSE326201 QC atlas (marker + CNV, same configs)."""
    import anndata as ad

    out_dir = dff.REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "validation"
    adata = ad.read_h5ad(out_dir / "qc_annotated.h5ad")
    adata = adata[adata.obs["qc_pass"]].copy()
    adata.layers["counts"] = adata.X
    annotated, report = an.annotate(adata, out_path=out_dir / "cell_annotations.parquet")
    annotated.write_h5ad(out_dir / "annotated_atlas.h5ad")
    console.print(f"[green]validation annotation done; {report}[/green]")
    del annotated, adata
    gc.collect()


@pseudobulk_app.command("validation-run")
def pseudobulk_validation_run():
    """Patient x sample x tissue x cell_type pseudobulk for GSE326201."""
    import anndata as ad

    out_dir = dff.REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "validation"
    adata = ad.read_h5ad(out_dir / "annotated_atlas.h5ad")
    df = pb.run_pseudobulk(adata, out_path=out_dir / "pseudobulk_counts.parquet")
    tissue = adata.obs.drop_duplicates("sample_id").set_index("sample_id")["tissue"]
    df["tissue"] = df["sample_id"].map(tissue)
    df.to_parquet(out_dir / "pseudobulk_counts.parquet", index=False)
    del adata, df
    gc.collect()
    console.print("[green]validation pseudobulk + tissue labels written[/green]")


@de_app.command("run")
def de_run(config: Path = typer.Option(dff.DEFAULT_CONFIG, "--config")):  # noqa: B008
    """Patient-aware pseudobulk DE for GSE151530 (ticket 09)."""
    cfg = dff.load_de_config(config)
    long = pd.read_parquet(cfg["input"])
    run_id = new_run_id()
    de, skipped = dff.differential_expression(long, cfg, run_id)
    out = dff.write_de(de, skipped, cfg)
    sig = int((de["padj"] < 0.05).sum()) if not de.empty else 0
    log_run("09 pseudobulk DE", {"config": str(config), "design": "~ patient_id + condition"},
            {"rows": len(de), "significant": sig, "skipped": len(skipped)},
            [out], **_mlflow_kwargs(cfg))
    console.print(f"[green]DE rows={len(de)} sig={sig} skipped={len(skipped)} -> {out}[/green]")


@de_app.command("validation-run")
def de_validation_run(config: Path = typer.Option(dff.DEFAULT_CONFIG, "--config")):  # noqa: B008
    """GSE326201: discovery-definition + lineage-matched contrasts (patient-paired)."""
    cfg = dff.load_de_config(config)
    vcfg = cfg["validation"]
    long = pd.read_parquet(vcfg["input"])
    run_id = new_run_id()
    de, skipped = dff.differential_expression(long, cfg, run_id, mode="validation")
    out = dff.write_de(de, skipped, cfg, mode="validation")
    sig = int((de["padj"] < 0.05).sum()) if not de.empty else 0
    log_run("12 validation DE", {"config": str(config), "cohort": vcfg["accession"]},
            {"rows": len(de), "significant": sig, "skipped": len(skipped)},
            [out], **_mlflow_kwargs(cfg))
    console.print(f"[green]validation DE rows={len(de)} sig={sig} -> {out}[/green]")


@pathways_app.command("run")
def pathways_run(config: Path = typer.Option(pa.DEFAULT_CONFIG, "--config")):  # noqa: B008
    """PROGENy + CollecTRI + GSEApy prerank (ticket 10)."""
    import pandas as pd

    cfg = pa.load_activity_config(config)
    de = pd.read_csv(cfg["de_input"])
    run_id = new_run_id()
    activity = pa.pathway_activity(de, cfg, run_id)
    out = pa.write_activity(activity, cfg)
    log_run("10 pathway activity", {"config": str(config), "method": cfg["decoupler_method"]},
            {"rows": len(activity), "sources": int(activity["source"].nunique())
             if not activity.empty else 0},
            [out], **_mlflow_kwargs(cfg))
    console.print(f"[green]pathway rows={len(activity)} -> {out}[/green]")


@rank_app.command("run")
def rank_run(config: Path = typer.Option(rk.DEFAULT_CONFIG, "--config")):  # noqa: B008
    """Evidence-tiered target candidates + evidence graph (ticket 11)."""
    import pandas as pd

    cfg = rk.load_tier_config(config)
    de = pd.read_csv(rk.DEFAULT_DE)
    pb_df = pd.read_parquet(rk.DEFAULT_PB)
    pw = pd.read_csv(rk.DEFAULT_PW)
    cohort = pd.read_csv(dff.REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "cohort_manifest.csv")
    run_id = new_run_id()
    networks = rk.load_networks(cfg)
    cand, graph = rk.rank_candidates(de, pb_df, pw, cfg, run_id,
                                     networks=networks, cohort=cohort)
    out, graph_out = rk.write_candidates(cand, graph, cfg)
    tiers = cand["tier"].value_counts().to_dict() if not cand.empty else {}
    log_run("11 target ranking", {"config": str(config)},
            {"candidates": len(cand), **{f"tier_{k}": v for k, v in tiers.items()}},
            [out, graph_out], tracking_uri="./mlruns", experiment="hcc-discovery-v0.1")
    console.print(f"[green]candidates={len(cand)} tiers={tiers} -> {out}[/green]")


@validate_app.command("run")
def validate_run(
    config: Path = typer.Option(dff.DEFAULT_CONFIG, "--config"),  # noqa: B008
    tiers_config: Path = typer.Option(rk.DEFAULT_CONFIG, "--tiers-config"),  # noqa: B008
):
    """Validate top targets in GSE326201 and fill replicate_in (ticket 12)."""
    import pandas as pd

    cfg = dff.load_de_config(config)
    tcfg = rk.load_tier_config(tiers_config)
    out_dir = dff.REPO_ROOT / "outputs" / "hcc-discovery-v0.1"
    candidates = pd.read_csv(out_dir / "target_candidates.csv")
    val_de = pd.read_csv(out_dir / "validation" / "differential_expression.csv")
    run_id = new_run_id()
    results, stats = va.validate_targets(candidates, val_de, tcfg, run_id)
    val_out = Path(tcfg["validation_output"])
    val_out.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(val_out, index=False)
    va.apply_validation_to_candidates(candidates, results, tcfg).to_csv(
        out_dir / "target_candidates.csv", index=False
    )
    discovery = pd.read_csv(out_dir / "differential_expression.csv")
    va.fill_replicate_in(discovery, results).to_csv(
        out_dir / "differential_expression.csv", index=False
    )
    log_run("12 independent validation", {"cohort": "GSE326201"},
            {f"validation_{k}": v for k, v in stats.items()}, [val_out],
            **_mlflow_kwargs(cfg))
    console.print(f"[green]validation {stats} -> {val_out}[/green]")


@report_app.command("build")
def report_build(
    output_dir: Path = typer.Option(  # noqa: B008
        dff.REPO_ROOT / "outputs" / "hcc-discovery-v0.1", "--output-dir"
    ),
):
    """Generate research_report.md from existing outputs."""
    path = va.write_research_report(output_dir)
    console.print(f"[green]report -> {path}[/green]")


@pipeline_app.command("run")
def pipeline_run(
    config: Path = typer.Option(  # noqa: B008
        dff.REPO_ROOT / "configs" / "scrna" / "pipeline.yaml", "--config"
    ),
    force: bool = typer.Option(False, "--force", help="Do not skip existing outputs"),
):
    """Chain steps 01-12 in separate processes (low memory)."""
    cfg = yaml.safe_load(Path(config).read_text("utf-8"))
    for step in cfg.get("steps", []):
        name = str(step["name"])
        targets = [dff.REPO_ROOT / p for p in step.get("skip_if_exists", [])]
        if not force and targets and all(p.exists() for p in targets):
            console.print(f"[yellow]skip {name}: outputs exist[/yellow]")
            continue
        cmd = [sys.executable, "-m", "omicsops.cli", *step["command"]]
        console.print(f"[bold]run {name}[/bold]: {' '.join(cmd[3:])}")
        proc = subprocess.run(cmd, cwd=dff.REPO_ROOT)  # noqa: S603 - config-owned commands
        if proc.returncode != 0:
            console.print(f"[red]FAILED {name} (exit {proc.returncode})[/red]")
            raise typer.Exit(code=1)
    console.print("[green]pipeline complete[/green]")


if __name__ == "__main__":
    app()