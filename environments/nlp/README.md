# nlp — biomedical adverse-event NLP environment (SPEC v1.2 addendum §4.2).

Purpose: P5 ADE NLP. Fine-tuned biomedical encoder for drug/AE NER + drug–AE
relation extraction, negation/speculation filters, LLM verifier on
uncertain/conflicting relations, MedDRA/RxNorm normalisation. GPU-oriented.

Kept isolated from `omics`/`imaging`: the transformers/torch stack has its own
pins (addendum §4.2).

## Pinning

`requirements.in` lists top-level dependencies (unpinned). Pin a reproducible
lock with uv:

```bash
uv pip compile environments/nlp/requirements.in -o environments/nlp/requirements.lock --python-version 3.11
uv pip sync environments/nlp/requirements.lock
```

A resolved `requirements.lock` (Python 3.11) is committed alongside this file.
Pinning is documented here, not executed in CI.