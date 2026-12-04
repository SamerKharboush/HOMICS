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
uv pip compile environments/pharmacogenomics/requirements.in -o environments/pharmacogenomics/requirements.lock --python-version 3.11
uv pip sync environments/pharmacogenomics/requirements.lock
```

**Lock not generated (resolution failed on this host).** `uv pip compile
environments/pharmacogenomics/requirements.in -o
environments/pharmacogenomics/requirements.lock --python-version 3.11` fails
because `pysam` (pulled in by `aldy`) has no prebuilt wheel for this platform
and must build from source, which needs a C toolchain/HTSlib headers absent
here. Exact error:

```
error: Failed to download and build `aldy==4.8.3`
  cause: Failed to install requirements from `build-system.requires`
  cause: Failed to build `pysam==0.24.1`
  cause: The build backend returned an error
  cause: Call to `setuptools.build_meta:__legacy__.get_requires_for_build_wheel` failed (exit code: 1)
         FileNotFoundError: [WinError 2] The system cannot find the file specified
```

Generate the lock on a Linux host with a C compiler and HTSlib available (or add
`--only-binary pysam` once a wheel exists). Pinning is documented here, not
executed in CI.