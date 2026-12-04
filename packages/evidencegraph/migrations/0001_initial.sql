-- Evidence graph: initial PostgreSQL schema (addendum §8.6).
-- Tables entities / edges / provenance with indexes and the edge-uniqueness
-- constraint on (source, type, target, provenance.source_id). Parity with
-- packages/evidencegraph/store.py (SQLAlchemy Core metadata.create_all).

CREATE TABLE IF NOT EXISTS entities (
    id     VARCHAR NOT NULL PRIMARY KEY,
    type   VARCHAR NOT NULL,
    attrs  JSONB   NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS ix_entities_type ON entities (type);

CREATE TABLE IF NOT EXISTS provenance (
    id                 SERIAL PRIMARY KEY,
    source_id          VARCHAR NOT NULL,
    source_type        VARCHAR NOT NULL,
    source_url         VARCHAR NOT NULL,
    evidence_type      VARCHAR NOT NULL,
    study_id           VARCHAR,
    cohort_id          VARCHAR,
    sample_count       INTEGER,
    statistical_result JSONB,
    confidence         DOUBLE PRECISION,
    extraction_method  VARCHAR,
    guideline_version  VARCHAR,
    created_at         TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS edges (
    id                   SERIAL PRIMARY KEY,
    source_id            VARCHAR NOT NULL REFERENCES entities (id),
    type                 VARCHAR NOT NULL,
    target_id            VARCHAR NOT NULL REFERENCES entities (id),
    provenance_id        INTEGER NOT NULL REFERENCES provenance (id),
    provenance_source_id VARCHAR NOT NULL,
    superseded_by        INTEGER REFERENCES edges (id),
    CONSTRAINT uq_edge_identity
        UNIQUE (source_id, type, target_id, provenance_source_id)
);

CREATE INDEX IF NOT EXISTS ix_edges_source ON edges (source_id);
CREATE INDEX IF NOT EXISTS ix_edges_target ON edges (target_id);
CREATE INDEX IF NOT EXISTS ix_edges_type   ON edges (type);