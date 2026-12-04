# configs/pgx/ — pharmacogenomics data tables

This directory holds the **data tables** that drive diplotype → phenotype
translation (`pharmacogenomics.phenotype`). The code never hard-codes CPIC/DPWG
allele-function or activity values; it reads them from a table file here.

## Files

| File | Purpose |
|---|---|
| `panel.yaml` | The frozen 10-gene P5 panel (addendum §7). Must match `pharmacogenomics.panel.PGX_PANEL`. |
| `phenotypes.yaml` | **Not shipped.** The allele-function / activity-score / phenotype table. Obtain it from CPIC (below) and place it here before any production run. |

## Obtaining the official phenotype table (do this, do not hand-type)

The production `phenotypes.yaml` must be generated from the official CPIC
guideline tables — never transcribed from memory.

1. **Source (CPIC allele-function + phenotype tables):**
   - CPIC allele functionality table: <https://cpicpgx.org/guidelines/cpic-allele-functionality/>
   - CPIC guideline / diplotype-to-phenotype tables: <https://cpicpgx.org/guidelines/>
   - (DPWG: <https://www.knmp.nl/dossiers/farmacogenetica>; FDA labels: <https://www.fda.gov/drugs/drug-approvals-and-databases> — lower precedence than CPIC, addendum §8.2.)
2. **Pin the version.** Record the exact CPIC release/version you downloaded in
   the table header (`name`, `version`) and in the phenotype records'
   `guideline_version`. A newer release supersedes the old one; keep the old
   record marked `superseded: true` with `superseded_by` (addendum §8.2).
3. **Record the checksum.** After downloading, append a row to
   `datasets/manifests/checksums.csv` with the source accession, file name,
   byte size, `sha256` and `downloaded_at` timestamp, exactly as the other
   frozen inputs are recorded. No modelling run may read a table that is not in
   the manifest with a recorded checksum (AGENTS.md non-negotiable rule).
4. **Convert** the official tables into the documented shape (see
   `pharmacogenomics/phenotype.py` module docstring): per gene, either an
   `activity` allele→value map plus ordered inclusive `ranges`, or an `explicit`
   diplotype→phenotype map.

## Synthetic test table

Unit tests use `tests/fixtures/pgx/SYNTHETIC_phenotypes.yaml`. It is clearly
labelled **SYNTHETIC**, contains invented values for test purposes only, and
must never be used for a real analysis or reported as a finding.