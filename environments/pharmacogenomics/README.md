# pharmacogenomics — star-allele calling + PGx environment (SPEC v1.2 addendum §4.2).

Purpose: P5 Pharmacogenomics Intelligence. Consensus star-allele calling
(PharmCAT + Aldy + PyPGx + Cyrius for CYP2D6) on GRCh38 VCF/BAM/CRAM, then
diplotype → CPIC/ClinPGx phenotype. Carries the Java/HTSlib stack.

## Java requirement

**PharmCAT requires a Java runtime** (e.g. OpenJDK 17). PharmCAT is a Java
application, not a Python wheel; install the JRE/JDK outside this Python
environment and put `java` on `PATH`. The other callers (Aldy, PyPGx, Cyrius)
are Python; HTSlib access is via `pysam`.

Kept isolated from `omics` and `imaging`: the Java toolchain conflicts with the
scvi-tools / CUDA pins (addendum §4.2).

## Pinning

`requirements.in` lists top-level dependencies (unpinned). Pin a reproducible
lock with uv:

```bash
uv pip compile environments/pharmacogenomics/requirements.in -o environments/pharmacogenomics/requirements.lock
uv pip sync environments/pharmacogenomics/requirements.lock
```

Pinning is documented here, not executed in CI.