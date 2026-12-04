# survival — multimodal survival modelling environment (SPEC v1.2 addendum §4.2).

Purpose: P6 survival. Cox / elastic-net Cox / random-survival-forest / DeepSurv
with calibration (slope, intercept, IPCW Brier at each horizon), subgroup
analysis with CIs, and site-held-out validation. CPU-oriented.

Kept isolated from `imaging` (CUDA/MONAI): the survival stack is CPU-only and
does not need the imaging pins (addendum §4.2).

## Pinning

`requirements.in` lists top-level dependencies (unpinned). Pin a reproducible
lock with uv:

```bash
uv pip compile environments/survival/requirements.in -o environments/survival/requirements.lock --python-version 3.11
uv pip sync environments/survival/requirements.lock
```

A resolved `requirements.lock` (Python 3.11) is committed alongside this file.
Pinning is documented here, not executed in CI.