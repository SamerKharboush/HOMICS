"""E-P5-POP population summary (addendum §6.1): per gene × population group.

Reports ``n_samples``, ``n_callable``, call rate, phenotype counts and
frequencies over the CALLABLE denominator, with Wilson 95% CIs. Related samples
are excluded given a relatedness list. Decision rule: report only — a missing
call is never imputed as a normal metabolizer, so non-callable samples stay out
of the phenotype denominator entirely.
"""
from __future__ import annotations

import math

import pandas as pd

Z_95 = 1.959963984540054  # two-sided 95% normal quantile (DESIGN PARAMETER)


def wilson_ci(k: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """Wilson score 95% CI for a binomial proportion ``k/n``.

    Returns ``(0.0, 0.0)`` when ``n == 0`` (no denominator, no estimate).
    """
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def population_summary(
    df: pd.DataFrame,
    related_ids: list[str] | None = None,
    *,
    gene_col: str = "gene",
    sample_col: str = "sample_id",
    population_col: str = "population",
    callable_col: str = "callable",
    phenotype_col: str = "phenotype",
) -> list[dict]:
    """Summarise phenotype frequencies per gene × population over callable n.

    ``df`` is a case-level frame with one row per (gene, sample). ``callable`` is
    truthy when the gene was callable for that sample. Rows whose ``sample_id``
    is in ``related_ids`` are excluded before grouping.
    """
    related = set(related_ids or [])
    if related:
        df = df[~df[sample_col].isin(related)]

    out: list[dict] = []
    for (gene, population), group in df.groupby([gene_col, population_col], sort=True):
        n_samples = len(group)
        callable_group = group[group[callable_col].astype(bool)]
        n_callable = len(callable_group)
        call_rate = (n_callable / n_samples) if n_samples else 0.0

        phenotypes: dict[str, dict] = {}
        if n_callable:
            counts = callable_group[phenotype_col].value_counts()
            for phenotype, count in counts.items():
                ci_low, ci_high = wilson_ci(int(count), n_callable)
                phenotypes[str(phenotype)] = {
                    "count": int(count),
                    "frequency": count / n_callable,
                    "ci_low": ci_low,
                    "ci_high": ci_high,
                }

        out.append(
            {
                "gene": gene,
                "population": population,
                "n_samples": n_samples,
                "n_callable": n_callable,
                "call_rate": call_rate,
                "phenotypes": phenotypes,
            }
        )
    return out