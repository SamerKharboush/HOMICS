# HepatoOmics Intelligence

Research-grade precision-oncology platform for hepatocellular carcinoma (HCC).
Research and decision support only: outputs are not diagnosis, prescribing or
treatment selection.

## Reproduce v0.1

Frozen inputs, versioned configs and one process per pipeline step:

```bash
uv sync
uv run ruff check .
uv run pytest -q
uv run hepato pipeline run --config configs/scrna/pipeline.yaml
```

Governance and spec: `docs/spec/SPEC-v1.2-addendum.md` (addendum to the frozen
`docs/spec/SPEC.md`), `DATA_GOVERNANCE.md`, `THIRD_PARTY_NOTICES.md`.

The pipeline chains tickets 01–12: catalog/checksums, cohort QC, scVI
integration, annotation, patient-level pseudobulk, PyDESeq2 DE, decoupler +
GSEApy activity, evidence-tiered ranking, and independent validation in
`GSE326201`. Existing outputs are skipped; pass `--force` to rebuild. Raw data
must first be fetched with `uv run hepato data download --accession <GSE>`;
checksums are in `datasets/manifests/`. External resource caches live in
gitignored `data/resources/`.

Generated report: `outputs/hcc-discovery-v0.1/research_report.md` (rebuild with
`uv run hepato report build`). All comparisons are logged in MLflow; run ids are
in `outputs/hcc-discovery-v0.1/run_manifest.json`. Cells are never replicates;
DE uses patient-level pseudobulk with `~ patient_id + condition`.
