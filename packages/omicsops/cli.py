"""hepato CLI — Typer entry point for the HCC Single-Cell Discovery batch.

Thin wrappers over pure functions in omicsops.*. Long/network operations print
progress via rich.
"""
from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from omicsops import catalog
from omicsops.ingestion import download as dl
from omicsops.ingestion import metadata as md
from omicsops.qc import filter_cohort as fc

app = typer.Typer(help="HepatoOmics HCC Single-Cell Discovery v0.1", no_args_is_help=True)
data_app = typer.Typer(help="Download + checksum raw data", no_args_is_help=True)
cohort_app = typer.Typer(help="Build + filter the cohort manifest", no_args_is_help=True)
catalog_app = typer.Typer(help="Dataset catalog", no_args_is_help=True)
app.add_typer(catalog_app, name="catalog")
app.add_typer(data_app, name="data")
app.add_typer(cohort_app, name="cohort")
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


if __name__ == "__main__":
    app()