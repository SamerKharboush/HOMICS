# Model cards

One YAML file per model version, named `<model>-<version>.yaml`. The schema is
frozen in `docs/spec/SPEC-v1.2-addendum.md` §2.2; the machine-checkable rules are
enforced by `packages/modelcards/`.

## Rules

- **Every metric needs provenance.** A metric row carries either `mlflow_run_id`
  (the value is ours) or `citation` (the value is published) — never neither.
  This is the AGENTS.md rule that every number comes from a logged run or a cited
  publication, in machine-checkable form.
- **Splits are patient-, site- or cohort-level.** `split_protocol` is one of
  `patient`, `site`, `cohort`. Cells or slices from one patient never appear in
  both train and test.
- **Research only.** `research_only_disclaimer` must be non-empty.

## Usage

```bash
# validate one card
hepato model-card validate experiments/model_cards/<model>-<version>.yaml

# validate every card (non-zero exit if any fails)
make validate-cards
```

Start from `TEMPLATE.yaml`; it is valid against the schema with an empty
`metrics` list and clearly marked placeholders.