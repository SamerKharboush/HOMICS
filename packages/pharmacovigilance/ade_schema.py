"""ADE NLP record + annotation models, JSONL I/O, kappa and adjudication.

Label taxonomy (addendum §8.3): ``DRUG``, ``ADVERSE_EVENT``, ``DOSE``; relation
``ADE_OF``; per-span ``negation`` and ``speculation`` flags. One JSONL record per
annotated span set::

    {"doc_id", "spans": [{"label","start","end","text","negation","speculation"}],
     "relations": [{"type":"ADE_OF","drug_span":n,"ae_span":n}],
     "annotator", "guideline_version"}

Cohen's kappa is computed per label at span level over the union of spans either
annotator marked with that label (positive-union convention): each item is 1 if
the annotator marked that (label, start, end) span, else 0. Both-absent items are
outside the union and not counted. Adjudication merges two annotators with a third
adjudicator: spans/relations both annotators agree on are kept, and the
adjudicator's spans/relations resolve the disagreements.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

Label = Literal["DRUG", "ADVERSE_EVENT", "DOSE"]
RelationType = Literal["ADE_OF"]
LABELS: tuple[str, ...] = ("DRUG", "ADVERSE_EVENT", "DOSE")


class AdjudicationError(ValueError):
    """Raised when an adjudicated reference cannot be formed."""


class Span(BaseModel):
    """One annotated span with label, offsets, text and evidence flags."""

    model_config = ConfigDict(extra="ignore")

    label: Label
    start: int
    end: int
    text: str = ""
    negation: bool = False
    speculation: bool = False

    def key(self) -> tuple[str, int, int]:
        return (self.label, self.start, self.end)


class Relation(BaseModel):
    """A drug-ADE relation referencing two span indices."""

    model_config = ConfigDict(extra="ignore")

    type: RelationType = "ADE_OF"
    drug_span: int
    ae_span: int

    def key(self) -> tuple[str, int, int]:
        return (self.type, self.drug_span, self.ae_span)


class ADEAnnotation(BaseModel):
    """One document's full annotation: spans, relations, annotator, guideline."""

    model_config = ConfigDict(extra="ignore")

    doc_id: str
    spans: list[Span] = []
    relations: list[Relation] = []
    annotator: str = ""
    guideline_version: str = ""


def load_jsonl(path: str | Path) -> list[ADEAnnotation]:
    """Load a JSONL annotation file into ``ADEAnnotation`` objects."""
    records: list[ADEAnnotation] = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                records.append(ADEAnnotation.model_validate_json(line))
    return records


def save_jsonl(path: str | Path, records: list[ADEAnnotation]) -> None:
    """Write ``ADEAnnotation`` objects to a JSONL file (one per line)."""
    with Path(path).open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(record.model_dump_json() + "\n")


def _span_marks(record: ADEAnnotation, label: str) -> set[tuple[int, int]]:
    return {(s.start, s.end) for s in record.spans if s.label == label}


def cohens_kappa(a: ADEAnnotation, b: ADEAnnotation, label: str) -> float:
    """Span-level Cohen's kappa for one label over the positive-union items."""
    marks_a = _span_marks(a, label)
    marks_b = _span_marks(b, label)
    items = marks_a | marks_b
    n = len(items)
    if n == 0:
        return 1.0  # no items to disagree on: perfect agreement by convention

    a1 = len(marks_a & marks_b)  # both marked
    a0 = n - len(marks_a | marks_b)  # both absent (always 0 here)
    b1_only = len(marks_b - marks_a)
    a1_only = len(marks_a - marks_b)
    # 2x2 over the union items:
    #            B=1     B=0
    #   A=1     a1      a1_only
    #   A=0   b1_only    a0(=0)
    po = (a1 + a0) / n
    p_a1 = (a1 + a1_only) / n
    p_b1 = (a1 + b1_only) / n
    pe = p_a1 * p_b1 + (1 - p_a1) * (1 - p_b1)
    if pe == 1.0:
        return 1.0
    return (po - pe) / (1 - pe)


def _merge_spans(a: ADEAnnotation, b: ADEAnnotation, adj: ADEAnnotation) -> list[Span]:
    keys_a = {s.key() for s in a.spans}
    keys_b = {s.key() for s in b.spans}
    agreed = keys_a & keys_b
    merged: dict[tuple[str, int, int], Span] = {}
    for span in (*a.spans, *b.spans):
        if span.key() in agreed:
            merged.setdefault(span.key(), span)
    for span in adj.spans:  # adjudicator resolves the disputed spans
        merged[span.key()] = span
    return list(merged.values())


def _merge_relations(
    a: ADEAnnotation, b: ADEAnnotation, adj: ADEAnnotation
) -> list[Relation]:
    keys_a = {r.key() for r in a.relations}
    keys_b = {r.key() for r in b.relations}
    agreed = keys_a & keys_b
    merged: dict[tuple[str, int, int], Relation] = {}
    for rel in (*a.relations, *b.relations):
        if rel.key() in agreed:
            merged.setdefault(rel.key(), rel)
    for rel in adj.relations:
        merged[rel.key()] = rel
    return list(merged.values())


def adjudicate(a: ADEAnnotation, b: ADEAnnotation, adj: ADEAnnotation) -> ADEAnnotation:
    """Merge two annotators with a third adjudicator into the reference set.

    The three records must share ``doc_id`` and ``guideline_version``; otherwise
    the merge is ambiguous and raises :class:`AdjudicationError`.
    """
    if not (a.doc_id == b.doc_id == adj.doc_id):
        raise AdjudicationError("doc_id mismatch across annotators and adjudicator")
    if not (a.guideline_version == b.guideline_version == adj.guideline_version):
        raise AdjudicationError("guideline_version mismatch across annotators and adjudicator")
    return ADEAnnotation(
        doc_id=a.doc_id,
        spans=_merge_spans(a, b, adj),
        relations=_merge_relations(a, b, adj),
        annotator=adj.annotator or "adjudicated",
        guideline_version=a.guideline_version,
    )