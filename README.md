# HepatoOmics Intelligence

[![Sponsor](https://img.shields.io/badge/Sponsor-GitHub-ea4aaa?logo=githubsponsors)](https://github.com/sponsors/SamerKharboush)
[![Hugging Face Space](https://img.shields.io/badge/%F0%9F%A4%97%20Run%20Demo-Hugging%20Face%20Space-8b7cf8)](https://huggingface.co/spaces/SamerKharboush/hepatoomics-intelligence)

**Research-grade precision-oncology platform for hepatocellular carcinoma (HCC).**
Three scientific engines, one provenance-tracked evidence graph, one reproducible
research workspace.

**[Run the interactive demo](https://huggingface.co/spaces/SamerKharboush/hepatoomics-intelligence)** &mdash;
drag-and-drop cohort audit, 12-step pipeline walkthrough, evidence-graph explorer
and published-baseline charts. Runs in the browser, no install.

> Research and decision support only. Outputs are not diagnosis, prescribing, or
> treatment selection.

Personal and non-commercial research use only. Commercial use requires separate
written permission; see [LICENSE](LICENSE).

---

## Platform at a glance

HepatoOmics Intelligence connects three scientific questions that are usually
answered by disconnected tools:

| Engine | Scientific question | Core output |
|---|---|---|
| **P4 - Tumor Target Intelligence** | Which cell populations and pathways drive HCC, and which targets deserve investigation? | Patient-aware, evidence-tiered target dossiers |
| **P5 - Pharmacogenomics Intelligence** | How do inherited variants shape drug-metabolizing phenotypes and adverse-event evidence? | Population star-allele atlas, CPIC phenotypes, traceable ADE evidence |
| **P6 - Multimodal HCC Risk Intelligence** | Do imaging, clinical, and transcriptomic signals jointly improve outcome prediction? | Externally validated, missing-modality-robust survival models |

The engines are deliberately **not** concatenated into one model. Single-cell
expression, germline pharmacogenomics, and tumor imaging are different evidence
types with different observational units and validation requirements. They are
joined through a shared **evidence graph** in which every edge carries
provenance: source, study, cohort, sample count, statistical result, confidence,
extraction method, and guideline version.

![System architecture](img/system_architecture.png)

*System architecture. P4 (scRNA-seq atlas, patient-aware pseudobulk DE, pathway
and communication analysis, evidence-tiered target scoring), P5 (population
WGS, SV-aware consensus star-allele calling, CPIC/ClinPGx phenotype translation,
biomedical ADE relation extraction), and P6 (frozen CT and WSI encoders,
scVI-derived RNA signatures, clinical covariates, missing-modality fusion,
calibrated survival heads) all emit typed, provenance-carrying entities and
edges into the shared evidence graph, which serves the dossiers, atlas, and risk
reports.*

---

## What makes the platform different

The comparison below is a capability audit, not a benchmark result. The
HepatoOmics column is the **planned** scope specified in the project
specification; it is not a claim of achieved performance. `unknown` means "not
verified" and is never treated as "no".

![Capability comparison](img/capability_comparison.png)

*Capability matrix across HCC-specific and general-purpose resources. HCCDB v2
is an expression browser without target ranking, PGx, or risk modeling. Open
Targets contributes target-disease evidence but no HCC single-cell or PGx layer.
PharmCAT covers star-allele calling alone. CELLxGENE / scAtlasLC provide atlas
data without a target-ranking or risk product. Generic TCGA multimodal
survival repositories partially cover tri-modal survival but not
missing-modality robustness or site-held-out validation as a headline result.*

![Capabilities per tool](img/capability_per_tool.png)

*Capability count per tool, split into yes / partial / planned. The HepatoOmics
bars are planned scope drawn from the specification, not measured results; the
comparison shows where the designed platform is intended to close gaps that
single-purpose resources leave open.*

### Four falsifiable claims

Every differentiating statement is written as a hypothesis tied to an
experiment. A claim is only "beaten" after the experiment is run and logged in
MLflow with a run id recorded in `benchmarks/results/`.

| ID | Hypothesis | Falsified if | Experiment |
|---|---|---|---|
| **H1** | One provenance-tracked graph yields target dossiers no expression-only resource can produce | The graph adds no queryable evidence beyond the three engines run separately | `E-Graph` |
| **H2** | Frozen-encoder tri-modal fusion retains discrimination under a missing modality, site-held-out | Full data does not beat each single-modality baseline, or dropping a modality collapses to clinical-only | `E-P6-MM` |
| **H3** | SV-aware consensus CYP2D6 calling beats the best single caller on GeT-RM (> 88.5%) | Measured concordance does not exceed the best single caller | `E-P5-CYP2D6` |
| **H4** | Site-held-out validation plus calibration and subgroup analysis changes reported performance materially | Site-held-out and random-split C-index differ by less than the confidence interval | `E-P6-SH` |

---

## Published baselines (targets to beat)

Each figure shows published values from `docs/research/sota-2026.md`; the dashed
line is the best published value in that panel, i.e. the target to beat. The
hatched bar marks "HepatoOmics: not yet measured" until a real MLflow-logged
result exists. Values from different papers use different splits and are **not**
directly comparable; compare within a paper.

### CYP2D6 star-allele calling (P5)

![CYP2D6 calling accuracy](img/CYP2D6_accuracy.png)

*Published CYP2D6 calling accuracy. GeT-RM 2026: PharmCAT (StellarPGx) 87.4%,
Aldy 88.5%, PyPGx 88.5%. Cyrius authors' 144-sample set: Cyrius 96.5%, Aldy
86.6%, Stargazer 83.8% (different sample set, not directly comparable). The
consensus caller must beat the best single caller on GeT-RM before H3 is
claimed.*

### HCC survival discrimination (P6)

![HCC survival C-index](img/HCC_survival.png)

*Published HCC survival C-index. UNI2 + CLAM pathology-only 0.7744;
TEMPO-HCC radiology-only 0.792, radiology + WSI 0.818, external 0.751;
CT deep + clinical 0.74; MUST full 0.742 (genomics missing 0.716, pathology
missing 0.739); multi-omics attention 0.637. HepatoOmics targets the unfilled
gap: tri-modal CT + WSI + RNA with missing-modality robustness under
site-held-out validation.*

### Liver tumour segmentation (P6)

![Liver tumour segmentation Dice](img/live_tumor_seg.png)

*Published liver tumour segmentation Dice on external HCC CT. nnU-Net tumour
Dice 0.3620, nnU-Net + transformer block 0.4655, SAM-Med3D semi-supervised
(20 labelled cases) 0.6008. Liver Dice for nnU-Net is 0.8587 and is reported
separately, not as a tumour result.*

### ADE relation extraction (P5)

![ADE relation extraction F1](img/ADE_relation.png)

*Published ADE relation-extraction F1 on ADE-Corpus V2. Leaderboard top is
KnowCoder-X at 84.45 F1; the split is unclear, so the platform reports both
in-corpus (fixed 10-fold) and cross-corpus (n2c2 2018 / PsyTAR) F1.*

---

## Reproducible v0.1 pipeline

Frozen inputs, versioned configs, one process per pipeline step:

```bash
uv sync
uv run ruff check .
uv run pytest -q
uv run hepato pipeline run --config configs/scrna/pipeline.yaml
```

The pipeline chains tickets 01-12: catalog and checksums, cohort QC, scVI
integration, annotation, patient-level pseudobulk, PyDESeq2 DE, decoupler +
GSEApy activity, evidence-tiered ranking, and independent validation in
`GSE326201`. Existing outputs are skipped; pass `--force` to rebuild. Raw data
must first be fetched with `uv run hepato data download --accession <GSE>`;
checksums live in `datasets/manifests/`. External resource caches live in
gitignored `data/resources/`.

Generated report: `outputs/hcc-discovery-v0.1/research_report.md` (rebuild with
`uv run hepato report build`). All comparisons are logged in MLflow; run ids are
in `outputs/hcc-discovery-v0.1/run_manifest.json`. Cells are never treated as
replicates; DE uses patient-level pseudobulk with `~ patient_id + condition`.

### Scientific guardrails (enforced, not aspirational)

- Patient- or site-level splits only. No cell or slice from one patient appears in both train and test.
- Every reported comparison number comes from an MLflow run or a cited publication. Never fabricated.
- Dataset versions are frozen and checksums recorded before modeling.
- Uncertain or missing genotypes are never treated as normal metabolizers.
- A drug-ADE co-mention is not a causal safety conclusion.
- Batch-corrected embeddings do not make cohorts biologically identical.

---

## Repository layout

```
apps/            FastAPI v1 API, Next.js research dashboard, Celery workers
packages/        omicsops, targetops, and engine packages (independently installable)
configs/         versioned pipeline and model configs
datasets/        manifests and frozen dataset metadata
benchmarks/      published baselines, capability matrix, MLflow-logged results
scripts/         comparison-plot and data-fetch utilities
tests/           unit, integration, scientific, and end-to-end suites
img/             figures used in this README
```

Full project specifications, governance documents, and development notes are
intentionally omitted from this source distribution.

---

## License and attribution

Copyright (c) 2026 Samer Kharboush. Released under the HepatoOmics Personal and
Non-Commercial Research License; see [LICENSE](LICENSE). Third-party software,
datasets, and other materials remain subject to their own licenses and terms.

If this platform supports your research, consider
[sponsoring the work](https://github.com/sponsors/SamerKharboush).
