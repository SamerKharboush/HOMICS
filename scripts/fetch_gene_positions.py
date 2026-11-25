"""Fetch GRCh38 gene positions (all Ensembl genes) for infercnvpy.

Writes configs/scrna/gene_positions_grch38.tsv with columns
ensembl_gene_id, chromosome, start, end, plus a header comment recording the source
and retrieval date. Only primary-assembly chromosomes 1-22, X and Y are kept.

Usage: uv run python scripts/fetch_gene_positions.py
"""
from __future__ import annotations

import datetime as dt
import io
from pathlib import Path

import pandas as pd
import requests

BIOMART = "https://www.ensembl.org/biomart/martservice"
QUERY = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Query>
<Query virtualSchemaName="default" formatter="TSV" header="1" uniqueRows="1"
       datasetConfigVersion="0.6">
  <Dataset name="hsapiens_gene_ensembl" interface="default">
    <Attribute name="ensembl_gene_id"/>
    <Attribute name="chromosome_name"/>
    <Attribute name="start_position"/>
    <Attribute name="end_position"/>
  </Dataset>
</Query>"""
CHROMS = [str(i) for i in range(1, 23)] + ["X", "Y"]
OUT = Path(__file__).resolve().parent.parent / "configs" / "scrna" / "gene_positions_grch38.tsv"


def main() -> None:
    resp = requests.get(BIOMART, params={"query": QUERY}, timeout=300)
    resp.raise_for_status()
    df = pd.read_csv(io.StringIO(resp.text), sep="\t")
    df.columns = ["ensembl_gene_id", "chromosome", "start", "end"]
    df = df[df["chromosome"].astype(str).isin(CHROMS)].drop_duplicates("ensembl_gene_id")
    if len(df) < 20000:
        raise SystemExit(f"BioMart returned only {len(df)} genes; refusing to overwrite {OUT}")
    stamp = dt.date.today().isoformat()
    with OUT.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"# source: Ensembl BioMart hsapiens_gene_ensembl (GRCh38), retrieved {stamp}\n")
        df.to_csv(fh, sep="\t", index=False)
    print(f"wrote {len(df)} genes -> {OUT}")


if __name__ == "__main__":
    main()
