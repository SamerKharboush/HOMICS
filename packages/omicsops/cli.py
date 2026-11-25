"""hepato CLI — Typer entry point for the HCC Single-Cell Discovery batch.

Thin wrappers over pure functions in omicsops.*. Long/network operations print
progress via rich.
"""
from __future__ import annotations

import gc
from pathlib import Path

import typer
from rich.console import Console

from omicsops import catalog
from omicsops.annotation import annotate as an
from omicsops.ingestion import download as dl
from omicsops.ingestion import load_gse151530 as ld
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
catalog_app = typer.Typer(help="Dataset catalog", no_args_is_help=True)
app.add_typer(catalog_app, name="catalog")
app.add_typer(data_app, name="data")
app.add_typer(cohort_app, name="cohort")
app.add_typer(qc_app, name="qc")
app.add_typer(integrate_app, name="integrate")
app.add_typer(annotate_app, name="annotate")
app.add_typer(pseudobulk_app, name="pseudobulk")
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

if __name__ == "__main__":
    app()