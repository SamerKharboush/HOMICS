"""FAERS disproportionality from a 2x2 table + openFDA URL builder.

2x2 layout (drug exposure × event)::

                event+   event-
        drug+     a        b
        drug-     c        d

PRR = [a/(a+b)] / [c/(c+d)]; ROR = (a*d)/(b*c). 95% CIs use the log method.
Chi-square is Pearson's 1-df statistic. When any cell is 0 a Haldane-Arend
0.5 correction is added to every cell before computing (and ``corrected`` is set).

A drug-ADE co-mention is not a causal safety conclusion; disproportionality is
not incidence and not causation. ``CAVEAT`` is attached to every result.

``build_openfda_url`` builds the query URL only — it performs no network I/O.
Network tests are marked ``@pytest.mark.network``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from urllib.parse import urlencode

import pandas as pd

CAVEAT = "disproportionality is not incidence or causation"
Z_95 = 1.959963984540054  # two-sided 95% normal quantile (DESIGN PARAMETER)

_OPENFDA_BASE = "https://api.fda.gov/drug/event.json"


@dataclass
class DisproportionalityResult:
    """PRR/ROR with 95% CIs, chi-square and the fixed caveat."""

    a: float
    b: float
    c: float
    d: float
    corrected: bool
    prr: float
    prr_ci_low: float
    prr_ci_high: float
    ror: float
    ror_ci_low: float
    ror_ci_high: float
    chi_square: float
    p_value: float
    caveat: str = CAVEAT


def _log_ci(estimate: float, se: float, z: float = Z_95) -> tuple[float, float]:
    log_est = math.log(estimate)
    return (math.exp(log_est - z * se), math.exp(log_est + z * se))


def compute_disproportionality(a: float, b: float, c: float, d: float) -> DisproportionalityResult:
    """Compute PRR, ROR, 95% CIs and chi-square from 2x2 cell counts."""
    a, b, c, d = float(a), float(b), float(c), float(d)
    corrected = 0 in (a, b, c, d)
    if corrected:  # Haldane-Arend 0.5 correction when any cell is 0
        a, b, c, d = a + 0.5, b + 0.5, c + 0.5, d + 0.5

    prr = (a / (a + b)) / (c / (c + d))
    prr_se = math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    prr_low, prr_high = _log_ci(prr, prr_se)

    ror = (a * d) / (b * c)
    ror_se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    ror_low, ror_high = _log_ci(ror, ror_se)

    n = a + b + c + d
    denom = (a + b) * (c + d) * (a + c) * (b + d)
    chi_square = n * (a * d - b * c) ** 2 / denom
    p_value = math.erfc(math.sqrt(chi_square / 2))  # survival of 1-df chi-square

    return DisproportionalityResult(
        a=a, b=b, c=c, d=d, corrected=corrected,
        prr=prr, prr_ci_low=prr_low, prr_ci_high=prr_high,
        ror=ror, ror_ci_low=ror_low, ror_ci_high=ror_high,
        chi_square=chi_square, p_value=p_value,
    )


def build_2x2(
    df: pd.DataFrame,
    drug_col: str,
    event_col: str,
    *,
    drug_true: object | None = None,
    event_true: object | None = None,
) -> tuple[float, float, float, float]:
    """Build 2x2 cell counts from a case-level dataframe.

    A row is drug+ if ``df[drug_col]`` equals ``drug_true`` (or is truthy when
    ``drug_true`` is ``None``); likewise for the event. Returns ``(a, b, c, d)``.
    """
    drug = _positive(df[drug_col], drug_true)
    event = _positive(df[event_col], event_true)
    a = int((drug & event).sum())
    b = int((drug & ~event).sum())
    c = int((~drug & event).sum())
    d = int((~drug & ~event).sum())
    return (a, b, c, d)


def _positive(series: pd.Series, marker: object | None) -> pd.Series:
    if marker is not None:
        return series == marker
    return series.astype(bool)


def build_openfda_url(
    drug: str,
    event: str | None = None,
    *,
    limit: int = 1000,
    extra_search: list[str] | None = None,
) -> str:
    """Build an openFDA FAERS query URL (no network call).

    ``drug`` and ``event`` are matched against ``patient.drug.medicinalproduct``
    and ``patient.reaction.reactionmeddrapt`` respectively.
    """
    terms = [f'patient.drug.medicinalproduct:"{drug}"']
    if event:
        terms.append(f'patient.reaction.reactionmeddrapt:"{event}"')
    terms.extend(extra_search or [])
    query = {"search": " AND ".join(terms), "limit": limit}
    return f"{_OPENFDA_BASE}?{urlencode(query)}"