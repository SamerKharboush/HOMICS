# omics — single-cell omics environment (SPEC v1.2 addendum §4.2).

Purpose: P4 Tumor Target Intelligence. Scanpy QC, scVI/scANVI integration,
patient-aware pseudobulk DE, decoupler/GSEApy pathway activity, CellTypist
annotation, infercnvpy CNV. Carries the scvi-tools stack.

Kept isolated from `imaging` (CUDA/MONAI) and `pharmacogenomics` (Java/HTSlib):
their pins conflict (addendum §4.2).

## Pinning

`requirements.in` lists top-level dependencies (unpinned). Pin a reproducible
lock with uv:

```bash
uv pip compile environments/omics/requirements.in -o environments/omics/requirements.lock --python-version 3.11
uv pip sync environments/omics/requirements.lock
```

A resolved `requirements.lock` (Python 3.11) is committed alongside this file.
Pinning is documented here, not executed in CI.