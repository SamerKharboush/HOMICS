"""Tests for ticket 07 — annotation: marker score, agreement, parquet output."""
from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
from omicsops.annotation import annotate as an


def _make_adata() -> ad.AnnData:
    # 6 cells: 2 malignant-like (ALB+), 2 T (CD3D+), 2 myeloid (LYZ+).
    genes = ["ALB", "APOA1", "CD3D", "CD8A", "LYZ", "CD68", "KRT19", "EPCAM"]
    x = np.zeros((6, len(genes)), dtype=np.float32)
    x[0, 0] = 5
    x[0, 1] = 4
    x[1, 0] = 5
    x[1, 1] = 4
    x[2, 2] = 5
    x[2, 3] = 4
    x[3, 2] = 5
    x[3, 3] = 4
    x[4, 4] = 5
    x[4, 5] = 4
    x[5, 4] = 5
    x[5, 5] = 4
    adata = ad.AnnData(
        X=x,
        obs=pd.DataFrame(
            {
                "sample_id": ["S1"] * 6,
                "patient_id": ["P1"] * 6,
                "Type": [
                    "Malignant cells",
                    "Malignant cells",
                    "T cells",
                    "T cells",
                    "TAMs",
                    "TAMs",
                ],
            },
            index=[f"c{i}" for i in range(6)],
        ),
        var=pd.DataFrame(index=genes),
    )
    adata.layers["counts"] = x.copy()
    return adata


def test_marker_scores_carry_mean_expression():
    adata = _make_adata()
    markers = an.load_markers()
    labels = an.marker_score_annotation(adata, markers)
    assert labels.iloc[0] in ("malignant", "hepatocyte")
    assert labels.iloc[2] in ("cd8_t", "cd4_t", "treg")
    assert labels.iloc[4] in ("myeloid", "macrophage", "monocyte")


def test_agreement_with_study_labels():
    adata = _make_adata()
    markers = an.load_markers()
    labels = an.marker_score_annotation(adata, markers)
    agree = an._agreement(labels, adata.obs["Type"])
    assert agree > 0.5  # cd8_t <-> T cells, myeloid <-> TAMs after canonicalisation


def test_annotate_writes_parquet(tmp_path):
    adata = _make_adata()
    out = tmp_path / "ann.parquet"
    _, report = an.annotate(adata, out_path=out)
    assert out.exists()
    df = pd.read_parquet(out)
    assert "cell_type" in df.columns
    assert "marker_label" in df.columns
    assert "malignancy_call" in df.columns
    assert report["n_cells"] == 6


def test_celltypist_graceful_skip(monkeypatch):
    adata = _make_adata()
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name.startswith("celltypist"):
            raise ImportError("offline")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    res = an.celltypist_annotation(adata)
    assert res is None


def test_infer_malignancy_detects_planted_cnv_gain():
    """Query cells with a chr1 gain score above the immune reference; refs mostly do not."""
    import anndata as ad
    import numpy as np
    import pandas as pd
    import scipy.sparse as sp
    from omicsops.annotation.annotate import infer_malignancy

    rng = np.random.default_rng(0)
    n_genes_per_chr, n_ref, n_query = 400, 80, 80
    chroms = ["1"] * n_genes_per_chr + ["2"] * n_genes_per_chr
    ids = [f"ENSG{i:011d}" for i in range(len(chroms))]
    starts = np.concatenate([np.arange(n_genes_per_chr)] * 2) * 10_000 + 1
    pos = pd.DataFrame({"ensembl_gene_id": ids, "chromosome": chroms,
                        "start": starts, "end": starts + 5_000})
    base = rng.poisson(5, size=(n_ref + n_query, len(ids))).astype(np.float32)
    base[n_ref:, :n_genes_per_chr] *= 3  # chr1 gain in query cells
    adata = ad.AnnData(
        X=sp.csr_matrix(base),
        obs=pd.DataFrame({"marker_label": ["cd8_t"] * n_ref + ["hepatocyte"] * n_query},
                         index=[f"c{i}" for i in range(n_ref + n_query)]),
        var=pd.DataFrame({"gene_ids": ids}, index=[f"g{i}" for i in range(len(ids))]),
    )
    adata.layers["counts"] = adata.X.copy()
    calls, note = infer_malignancy(adata, cell_type_key="marker_label", gene_positions=pos,
                                   window_size=50)
    assert "threshold" in note
    query = calls["malignancy_call"].iloc[n_ref:]
    ref = calls["malignancy_call"].iloc[:n_ref]
    assert (query == "malignant").mean() > 0.9
    assert (ref == "malignant").mean() <= 0.05


def test_infer_malignancy_reports_why_it_skipped():
    import anndata as ad
    import numpy as np
    import pandas as pd
    from omicsops.annotation.annotate import infer_malignancy

    adata = ad.AnnData(
        X=np.ones((4, 3), dtype=np.float32),
        obs=pd.DataFrame({"marker_label": ["cd8_t", "cd8_t", "hepatocyte", "hepatocyte"]},
                         index=list("abcd")),
        var=pd.DataFrame(index=["x", "y", "z"]),
    )
    calls, note = infer_malignancy(adata, cell_type_key="marker_label")
    assert (calls["malignancy_call"] == "unknown").all()
    assert note.startswith("skipped: only 0 genes")
