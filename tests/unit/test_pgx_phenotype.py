"""Unit tests for diplotype→phenotype translation, precedence and supersession."""
from __future__ import annotations

from pathlib import Path

from pharmacogenomics.adapters._common import make_call
from pharmacogenomics.consensus import consensus_call
from pharmacogenomics.models import ConsensusStatus, PhenotypeCall
from pharmacogenomics.phenotype import (
    INDETERMINATE,
    apply_guideline_precedence,
    load_phenotype_table,
    translate_consensus,
    translate_diplotype,
)

FIX = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "pgx"
TABLE = load_phenotype_table(FIX / "SYNTHETIC_phenotypes.yaml")


def test_activity_table_translation():
    assert translate_diplotype("CYP2D6", "*1/*1", TABLE) == "Normal Metabolizer"
    assert translate_diplotype("CYP2D6", "*4/*4", TABLE) == "Poor Metabolizer"
    assert translate_diplotype("CYP2D6", "*1/*4", TABLE) == "Intermediate Metabolizer"


def test_explicit_table_translation():
    assert translate_diplotype("TPMT", "*1/*1", TABLE) == "Normal Metabolizer"
    assert translate_diplotype("TPMT", "*2/*2", TABLE) == "Poor Metabolizer"


def test_unknown_allele_is_indeterminate_not_normal():
    assert translate_diplotype("CYP2D6", "*1/*99", TABLE) == INDETERMINATE
    assert translate_diplotype("CYP2D6", None, TABLE) == INDETERMINATE


def _pc(guideline, version, phenotype="Normal Metabolizer"):
    return PhenotypeCall(
        gene="CYP2D6", sample_id="S1", diplotype="*1/*1", phenotype=phenotype,
        guideline_name=guideline, guideline_version=version,
    )


def test_cpic_beats_dpwg_beats_fda():
    calls = [_pc("FDA", "1.0"), _pc("DPWG", "1.0"), _pc("CPIC", "1.0")]
    out = apply_guideline_precedence(calls)
    gov = [c for c in out if not c.superseded]
    assert len(gov) == 1 and gov[0].guideline_name == "CPIC"
    superseded = {c.guideline_name: c.superseded_by for c in out if c.superseded}
    assert superseded["DPWG"] and superseded["FDA"]


def test_newer_version_supersedes_older_same_guideline():
    calls = [_pc("CPIC", "1.0"), _pc("CPIC", "2.0")]
    out = apply_guideline_precedence(calls)
    gov = [c for c in out if not c.superseded]
    assert len(gov) == 1 and gov[0].guideline_version == "2.0"
    old = next(c for c in out if c.superseded)
    assert old.guideline_version == "1.0"
    assert old.superseded_by == gov[0].id or old.superseded_by.endswith("CPIC:2.0")


def test_discordant_translates_to_indeterminate():
    calls = [
        make_call("PharmCAT", "CYP2C19", "S1", "*1/*1"),
        make_call("Aldy", "CYP2C19", "S1", "*1/*2"),
    ]
    consensus = consensus_call(calls)
    assert consensus.status == ConsensusStatus.DISCORDANT
    pc = translate_consensus(consensus, TABLE, guideline_name="CPIC", guideline_version="1.0")
    assert pc.phenotype == INDETERMINATE
    assert pc.phenotype != "Normal Metabolizer"


def test_no_call_translates_to_indeterminate():
    calls = [make_call("PharmCAT", "CYP2D6", "S1", None)]
    consensus = consensus_call(calls)
    pc = translate_consensus(consensus, TABLE, guideline_name="CPIC", guideline_version="1.0")
    assert pc.phenotype == INDETERMINATE


def test_sv_uncertain_without_resolution_is_indeterminate():
    calls = [
        make_call("PharmCAT", "CYP2D6", "S1", "*1/*1", copy_number=2),
        make_call("Aldy", "CYP2D6", "S1", "*1/*2", copy_number=3),
    ]
    consensus = consensus_call(calls)
    pc = translate_consensus(consensus, TABLE, guideline_name="CPIC", guideline_version="1.0")
    assert consensus.status == ConsensusStatus.SV_UNCERTAIN
    assert pc.phenotype == INDETERMINATE