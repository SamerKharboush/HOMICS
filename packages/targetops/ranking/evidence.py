"""External evidence and provenance-tracked graph edges (ticket 11).

All external calls are optional and cached under ``data/resources/``. A failed
or unavailable lookup returns None (written as "unknown"), never zero. Graph
nodes/edges follow SPEC §6: typed entities, typed edges, per-edge provenance.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")


def _provenance(source: str, version: str, url: str, evidence_type: str, **extra: object) -> dict:
    """SPEC §6.2 fields plus the four fields required by the sprint brief."""
    return {
        "source_id": source,
        "source_type": source,
        "source": source,
        "source_url": url,
        "version": version,
        "evidence_type": evidence_type,
        "study_id": "hcc-discovery-v0.1",
        "cohort_id": extra.get("cohort_id", "GSE151530"),
        "sample_count": extra.get("sample_count"),
        "statistical_result": extra.get("statistical_result"),
        "confidence": extra.get("confidence"),
        "extraction_method": extra.get("extraction_method", "computed"),
        "guideline_version": None,
        "retrieved_at": _now(),
        "created_at": _now(),
        "run_id": extra.get("run_id"),
    }


def provenance(source: str, version: str, url: str, evidence_type: str, **extra: object) -> dict:
    """Public alias for the SPEC §6.2 provenance object."""
    return _provenance(source, version, url, evidence_type, **extra)


def _graph_edge(
    source: str,
    target: str,
    relation: str,
    prov: dict,
) -> dict:
    return {"source": source, "target": target, "relation": relation, "provenance": prov}


def _node(node_id: str, node_type: str, **attrs: object) -> dict:
    return {"id": node_id, "type": node_type, **attrs}


def build_evidence_graph(
    candidates: pd.DataFrame,
    de: pd.DataFrame,
    pathway: pd.DataFrame,
    cohort: pd.DataFrame,
    run_id: str,
    cfg: dict,
    pseudobulk: pd.DataFrame | None = None,
) -> dict:
    """Build typed nodes and typed, provenance-carrying edges from real outputs."""
    nodes: dict[tuple[str, str], dict] = {}
    edges: list[dict] = []

    def add_node(node_id: str, node_type: str, **attrs: object) -> str:
        key = (node_type, str(node_id))
        nodes.setdefault(key, _node(str(node_id), node_type, **attrs))
        return f"{node_type}:{node_id}"

    def edge(src: str, dst: str, relation: str, source: str, version: str, url: str,
             evidence_type: str, **extra: object) -> None:
        edges.append(_graph_edge(src, dst, relation, _provenance(
            source, version, url, evidence_type, run_id=run_id, **extra
        )))

    add_node("EFO_0000182", "Dataset", label="HCC requested disease ID")
    add_node("GSE151530", "Dataset", role="primary_discovery", accession="GSE151530")
    if not cohort.empty and "patient_id" in cohort:
        for patient in sorted(set(cohort["patient_id"].dropna().astype(str))):
            add_node(patient, "Sample", dataset="GSE151530")
    for source in sorted(set(pathway["source"].dropna().astype(str))) if not pathway.empty else []:
        add_node(source, "Pathway")
    for gene in sorted(set(candidates["gene"].dropna().astype(str))):
        add_node(gene, "Gene")
    for cell_type in sorted(set(candidates["cell_type"].dropna().astype(str))):
        add_node(cell_type, "CellPopulation", dataset="GSE151530")

    de_by_key = {
        (str(r.cell_type), str(r.gene)): r
        for r in de[["cell_type", "gene", "log2FC", "padj", "contrast", "n_patients"]]
        .itertuples(index=False)
    }
    for row in candidates.itertuples(index=False):
        gene_id = add_node(str(row.gene), "Gene")
        cell_id = add_node(str(row.cell_type), "CellPopulation", dataset="GSE151530")
        evidence_sources = str(getattr(row, "evidence_sources", "")).split(";")
        if not evidence_sources or evidence_sources == [""]:
            evidence_sources = ["pseudobulk_counts.parquet"]
        for src in evidence_sources:
            src_id = add_node(src, "Source", role="evidence_source")
            edge(gene_id, cell_id, "EXPRESSES", src, "0.1", "outputs/hcc-discovery-v0.1",
                 "malignant_specificity", cohort_id="GSE151530",
                 statistical_result={"log2FC": float(row.malignant_specificity_log2)
                                     if getattr(row, "malignant_specificity_log2", None) is not None
                                     and not pd_isna(row.malignant_specificity_log2) else None},
                 extraction_method="pseudobulk mean comparison")
            edge(src_id, gene_id, "HAS_EVIDENCE", src, "0.1", "outputs/hcc-discovery-v0.1",
                 "candidate_ranking", cohort_id="GSE151530")
        hit = de_by_key.get((str(row.cell_type), str(row.gene)))
        if hit is not None:
            edge(gene_id, cell_id, "ASSOCIATED_WITH", "PyDESeq2", "0.7.0",
                 "https://pydeseq2.readthedocs.io", "differential_expression",
                 cohort_id="GSE151530", sample_count=int(hit.n_patients),
                 statistical_result={"log2FC": float(hit.log2FC), "padj": float(hit.padj)},
                 confidence=float(row.patient_consistency)
                 if not pd_isna(row.patient_consistency) else None)

    cand_types = sorted(set(candidates["cell_type"].dropna().astype(str)))
    if pseudobulk is not None and not pseudobulk.empty and "patient_id" in pseudobulk:
        pairs = {
            (str(p), str(c))
            for p, c in zip(pseudobulk["patient_id"], pseudobulk["cell_type"], strict=True)
            if str(c) in cand_types
        }
        for patient, cell_type in sorted(pairs):
            edge(add_node(patient, "Sample", dataset="GSE151530"),
                 add_node(cell_type, "CellPopulation", dataset="GSE151530"),
                 "HAS_CELL_POPULATION", "pseudobulk_counts.parquet", "0.1",
                 "outputs/hcc-discovery-v0.1", "cohort_membership",
                 cohort_id="GSE151530", extraction_method="patient x cell_type aggregation")

    if not pathway.empty and "padj" in pathway:
        for row in pathway[pathway["padj"] < 0.05].itertuples(index=False):
            cell_type = str(getattr(row, "cell_type", ""))
            if cell_type not in cand_types:
                continue
            source = str(row.source)
            pid = add_node(source, "Pathway", source_type=str(row.source_type))
            edge(pid, add_node(cell_type, "CellPopulation", dataset="GSE151530"),
                 "ENRICHED_IN", str(row.resource_version), "0.1",
                 "outputs/hcc-discovery-v0.1", str(row.source_type),
                 cohort_id="GSE151530", statistical_result={
                     "score": float(row.score), "padj": float(row.padj),
                 })

    ot_cfg = cfg.get("open_targets", {})
    if ot_cfg.get("enabled", True):
        ot_id = add_node("OpenTargets", "Source", role="external_api")
        for gene in sorted(set(candidates["gene"].dropna().astype(str))):
            edge(ot_id, add_node(gene, "Gene"), "ANNOTATES", "OpenTargets",
                 str(ot_cfg.get("api_version", "v4")), str(ot_cfg.get("api", "")),
                 "tractability_and_genetics", cohort_id=str(cfg.get("disease_id", "EFO_0000182")))

    return {
        "schema_version": "1.0",
        "spec": "docs/spec/SPEC.md §6",
        "nodes": list(nodes.values()),
        "edges": edges,
        "edge_count": len(edges),
        "node_count": len(nodes),
    }


def pd_isna(value: object) -> bool:
    """Small local helper for optional numeric fields."""
    return bool(pd.isna(value))


def _cached_get(url: Path | str, cache_file: Path, timeout: float) -> dict | None:
    cached = _read_json(cache_file)
    if cached is not None:
        return cached
    try:
        resp = requests.get(str(url), timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001 - optional resource; unknown, never zero
        logger.warning("optional resource unavailable (%s): %s", cache_file.name, exc)
        return None
    _write_json(cache_file, payload)
    return payload


def open_targets_hcc_targets(cfg: dict, cache_dir: Path) -> dict[str, dict] | None:
    """Cache the Open Targets HCC associated-target list, keyed by approved symbol."""
    ot = cfg.get("open_targets", {})
    if not ot.get("enabled", True):
        return None
    path = cache_dir / "open_targets_hcc_targets.json"
    cached = _read_json(path)
    if cached is not None and "targets" in cached:
        return cached["targets"]
    disease_requested = str(cfg.get("disease_id", "EFO_0000182"))
    api = str(ot["api"])
    timeout = float(cfg.get("timeouts", {}).get("network_seconds", 30))
    query = (
        "query D($id: String!, $index: Int!) { disease(efoId: $id) { id name "
        "associatedTargets(page: {index: $index, size: 1000}) { count rows { score "
        "target { id approvedSymbol } } } } }"
    )
    try:
        r = requests.post(api, json={"query": query,
                                     "variables": {"id": disease_requested, "index": 0}},
                          timeout=timeout)
        r.raise_for_status()
        disease = (r.json().get("data") or {}).get("disease")
        if disease is None:
            # Open Targets v4 resolves HCC as MONDO_0007256; record the alias.
            resolved = _search_disease(
                api, str(cfg.get("disease_label", "hepatocellular carcinoma")), timeout
            ) or _search_disease(api, disease_requested, timeout)
            if resolved is None:
                return None
            r = requests.post(api, json={"query": query,
                                         "variables": {"id": resolved, "index": 0}},
                              timeout=timeout)
            r.raise_for_status()
            disease = (r.json().get("data") or {}).get("disease")
        if disease is None:
            return None
        resolved_id = disease["id"]
        targets: dict[str, dict] = {}
        index = 0
        while True:
            if index:
                r = requests.post(api, json={"query": query,
                                             "variables": {"id": resolved_id, "index": index}},
                                  timeout=timeout)
                r.raise_for_status()
                disease = (r.json().get("data") or {}).get("disease") or disease
            assoc = disease["associatedTargets"]
            for row in assoc["rows"]:
                symbol = row["target"]["approvedSymbol"]
                targets[symbol] = {
                    "ensembl_id": row["target"]["id"], "score": row["score"],
                }
            if len(targets) >= assoc["count"] or not assoc["rows"] or index >= 20:
                break
            index += 1
    except Exception as exc:  # noqa: BLE001
        logger.warning("Open Targets association lookup unavailable: %s", exc)
        return None
    _write_json(path, {
        "requested_disease_id": disease_requested, "resolved_disease_id": resolved_id,
        "disease_name": disease["name"], "retrieved_at": _now(), "targets": targets,
    })
    return targets


def _search_disease(api: str, term: str, timeout: float) -> str | None:
    q = ('query S($q: String!) { search(queryString: $q, entityNames: ["disease"]) '
         '{ hits { id name } } }')
    r = requests.post(api, json={"query": q, "variables": {"q": term}}, timeout=timeout)
    r.raise_for_status()
    hits = (r.json().get("data") or {}).get("search", {}).get("hits", [])
    for hit in hits:
        if "hepatocellular carcinoma" in hit["name"].lower():
            return str(hit["id"])
    return str(hits[0]["id"]) if hits else None


def open_targets_tractability(
    gene: str, ensembl_id: str, cfg: dict, cache_dir: Path
) -> dict | None:
    """Cached tractability flags for one target."""
    ot = cfg.get("open_targets", {})
    if not ot.get("enabled", True) or not ensembl_id:
        return None
    path = cache_dir / "open_targets" / f"{gene}.json"
    cached = _read_json(path)
    if cached is not None:
        return cached
    api = str(ot["api"])
    timeout = float(cfg.get("timeouts", {}).get("network_seconds", 30))
    q = ('query T($id: String!) { target(ensemblId: $id) { id approvedSymbol '
         'tractability { label value modality } } }')
    try:
        r = requests.post(api, json={"query": q, "variables": {"id": ensembl_id}}, timeout=timeout)
        r.raise_for_status()
        target = (r.json().get("data") or {}).get("target")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Open Targets tractability unavailable for %s: %s", gene, exc)
        return None
    if target is None:
        return None
    payload = {"gene": gene, "ensembl_id": ensembl_id, "retrieved_at": _now(),
               "tractability": target["tractability"]}
    _write_json(path, payload)
    return payload


HPA_API = "https://www.proteinatlas.org/api/search_download.php"


def classify_normal_tissue(specificity: str, enriched: dict | None) -> str:
    """HPA RNA tissue specificity -> coarse safety class for an HCC target.

    - expressed/enriched in normal **liver** -> "low" (on-target, off-tumour
      hepatotoxicity; e.g. ALB, APOA2);
    - "Low tissue specificity" (broadly expressed) -> "low";
    - enriched/enhanced in other tissues only -> "medium";
    - "Not detected" in normal tissues -> "high";
    - anything else -> "unknown".
    """
    tissues = {str(k).lower() for k in (enriched or {})}
    spec = (specificity or "").strip().lower()
    if "liver" in tissues:
        return "low"
    if spec == "low tissue specificity":
        return "low"
    if spec in {"tissue enriched", "group enriched", "tissue enhanced"}:
        return "medium"
    if spec == "not detected":
        return "high"
    return "unknown"


def normal_tissue_safety(gene: str, ensembl_id: str, cfg: dict, cache_dir: Path) -> dict | None:
    """Cached HPA RNA tissue specificity (JSON API) -> safety class; unknown on failure."""
    nt = cfg.get("normal_tissue", {})
    if not nt.get("enabled", True):
        return None
    path = cache_dir / "normal_tissue_hpa" / f"{gene}.json"
    cached = _read_json(path)
    if cached is not None:
        return cached
    if not ensembl_id:
        return None
    timeout = float(cfg.get("timeouts", {}).get("network_seconds", 30))
    params = {"search": ensembl_id, "format": "json", "compress": "no",
              "columns": "g,eg,rnats,rnatd,rnatsm"}
    try:
        resp = requests.get(HPA_API, params=params, timeout=timeout)
        resp.raise_for_status()
        hits = [h for h in resp.json() if h.get("Ensembl") == ensembl_id]
    except Exception as exc:  # noqa: BLE001 - optional resource; unknown, never zero
        logger.warning("HPA normal-tissue lookup unavailable for %s: %s", gene, exc)
        return None
    if not hits:
        return None
    hit = hits[0]
    specificity = str(hit.get("RNA tissue specificity") or "unknown")
    enriched = hit.get("RNA tissue specific nTPM") or {}
    payload = {
        "gene": gene, "ensembl_id": ensembl_id,
        "hpa_tissue_specificity": specificity,
        "hpa_tissue_distribution": hit.get("RNA tissue distribution"),
        "hpa_enriched_tissues": enriched,
        "safety": classify_normal_tissue(specificity, enriched),
        "source_url": f"https://www.proteinatlas.org/{ensembl_id}-{quote(gene)}",
        "retrieved_at": _now(),
    }
    _write_json(path, payload)
    return payload


def literature_count(gene: str, cfg: dict, cache_dir: Path) -> int | None:
    """Optional PubMed gene x HCC co-mention count; cache, never zero on failure."""
    lit = cfg.get("literature", {})
    if not lit.get("enabled", True):
        return None
    path = cache_dir / "literature" / f"{gene}.json"
    cached = _read_json(path)
    if cached is not None:
        return cached.get("count")
    timeout = float(cfg.get("timeouts", {}).get("network_seconds", 30))
    term = quote(f"{gene}[Gene] AND hepatocellular carcinoma")
    url = f"{lit['api']}?db=pubmed&term={term}&retmode=json&retmax=0"
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        count = int(resp.json()["esearchresult"]["count"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("PubMed count unavailable for %s: %s", gene, exc)
        return None
    _write_json(path, {"gene": gene, "count": count, "source_url": url, "retrieved_at": _now()})
    return count
