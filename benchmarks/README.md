# Benchmark harness

The benchmark harness keeps published comparison numbers and (later) our own
measured results in version-controlled CSVs, then renders comparison figures for
the SPEC. It never invents numbers.

## Files

| File | Purpose |
|---|---|
| `published_baselines.csv` | Published numbers copied **exactly** from `docs/research/sota-2026.md`. This is the only permitted source of published values. |
| `capability_matrix.csv` | Qualitative capability comparison across tools. Competitor cells are `yes`, `partial`, `no` or `unknown`. HepatoOmics cells are `planned` (specified, not built) until a measured result replaces them. |
| `results/*.csv` | Optional. Our own measured results. Same columns as `published_baselines.csv`, with `method` starting `HepatoOmics`. |

### `published_baselines.csv` / `results/*.csv` columns

`engine,task,dataset,method,metric,value,higher_is_better,source_url,note`

- `engine` — `P4`, `P5` or `P6`.
- `task` — one of the plot task groups: `CYP2D6 star-allele calling`,
  `HCC survival`, `liver tumour segmentation`, `ADE relation extraction`
  (other tasks are allowed but are not auto-plotted).
- `metric` — `accuracy`, `C-index`, `Dice` or `F1`.
- `value` — numeric, copied verbatim from the source.
- `higher_is_better` — `true` / `false`.
- `source_url` — must appear verbatim in `sota-2026.md` (published rows).
- `note` — free text. **For a HepatoOmics row this must carry the MLflow run id.**

## Adding a measured result

1. Run the experiment with MLflow tracking enabled.
2. Create or append a row in `benchmarks/results/<engine>.csv`:

   ```
   P6,HCC survival,TCGA-LIHC site-held-out,HepatoOmics tri-modal fusion,C-index,0.xxxx,true,,MLflow run <run-id>; site-held-out; seed 0
   ```

   The `source_url` may be empty for our own rows. The `note` **must** contain
   `MLflow run <run-id>` so the number is traceable. Rows without a run id will
   be rejected in review.

3. Re-render figures:

   ```
   python scripts/make_comparison_plots.py
   ```

   A measured HepatoOmics result replaces the hatched "not yet measured"
   placeholder with a highlighted bar.

## Rules

- Every published number traces to `docs/research/sota-2026.md`; the test suite
  enforces this (`tests/test_benchmarks.py`).
- Numbers from different papers use different splits and are **not** directly
  comparable. Compare within a paper.
- Never fabricate a result. No MLflow run id, no row.
- Patient-level / site-level splits only.

## Figures

Rendered to `docs/spec/figures/` as both PNG and SVG:

- `capability_matrix.{png,svg}` — heatmap of the capability matrix.
- `task_cyp2d6_calling`, `task_hcc_survival`,
  `task_liver_tumour_segmentation`, `task_ade_relation_extraction` — horizontal
  bars of published baselines with a dashed "target to beat" line.
- `differentiation.{png,svg}` — yes/partial counts per tool.