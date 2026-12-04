# imaging — DICOM + MONAI environment (SPEC v1.2 addendum §4.2).

Purpose: P6 imaging. DICOM processing (de-identify per addendum §5.1 → QC →
orientation/spacing → registration), nnU-Net + transformer segmentation, frozen
CT foundation encoders (Merlin/VoxelFM), PyRadiomics interpretable baseline.
Carries the CUDA/MONAI stack.

Kept isolated from `omics` and `pharmacogenomics`: CUDA/MONAI pins conflict with
scvi-tools and the Java toolchain (addendum §4.2).

## Pinning

`requirements.in` lists top-level dependencies (unpinned). Pin a reproducible
lock with uv:

```bash
uv pip compile environments/imaging/requirements.in -o environments/imaging/requirements.lock --python-version 3.11
uv pip sync environments/imaging/requirements.lock
```

A resolved `requirements.lock` (Python 3.11) is committed alongside this file.
Pinning is documented here, not executed in CI.