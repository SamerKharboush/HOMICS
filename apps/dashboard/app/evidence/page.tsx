import Link from "next/link";
import { api, isEngineNotAvailable, type EvidenceEdge, type EvidenceNode } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function EvidencePage({
  searchParams,
}: {
  searchParams: Promise<{ namespace?: string; q?: string; id?: string }>;
}) {
  const sp = await searchParams;
  const namespace = sp.namespace || undefined;
  const q = sp.q || undefined;
  const entityId = sp.id || undefined;

  let nodes: EvidenceNode[] = [];
  let edges: EvidenceEdge[] = [];
  let current: EvidenceNode | null = null;
  let error: string | undefined;

  try {
    if (entityId) {
      const res = await api.evidenceEntity(entityId);
      current = res.node;
      edges = res.edges;
    } else {
      const res = await api.evidence(namespace, q);
      nodes = res.items;
    }
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      error = "Evidence graph is not available yet.";
    } else {
      error = err instanceof Error ? err.message : "Evidence lookup failed.";
    }
  }

  return (
    <>
      <h1>Evidence Graph</h1>
      <form className="panel" method="get" style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
        <input
          name="namespace"
          placeholder="namespace (HGNC, MONDO, RXNORM…)"
          defaultValue={namespace}
          style={{ flex: "1 1 220px", padding: "0.4rem" }}
        />
        <input
          name="q"
          placeholder="search"
          defaultValue={q}
          style={{ flex: "1 1 160px", padding: "0.4rem" }}
        />
        <button type="submit">Search</button>
      </form>

      {error ? <div className="error-box">{error}</div> : null}

      {entityId ? (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1.1rem" }}>
            Neighbours of <code>{entityId}</code>{" "}
            <Link href="/evidence" style={{ fontSize: "0.85rem", color: "var(--accent)" }}>
              (back)
            </Link>
          </h2>
          {current ? (
            <p className="muted">
              Node type: {current.type}
            </p>
          ) : (
            <p className="muted">No node with that namespaced ID.</p>
          )}
          {edges.length === 0 ? (
            <p className="muted">No edges.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Source</th>
                  <th>Relation</th>
                  <th>Target</th>
                  <th>Provenance</th>
                </tr>
              </thead>
              <tbody>
                {edges.map((e, i) => (
                  <tr key={i}>
                    <td>
                      <Link href={`/evidence?id=${encodeURIComponent(e.source)}`}>
                        <code>{e.source}</code>
                      </Link>
                    </td>
                    <td>{e.relation}</td>
                    <td>
                      <Link href={`/evidence?id=${encodeURIComponent(e.target)}`}>
                        <code>{e.target}</code>
                      </Link>
                    </td>
                    <td className="muted">
                      {e.provenance.source_id} · {e.provenance.evidence_type}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ) : (
        <div className="panel">
          {nodes.length === 0 && !error ? (
            <p className="muted">No entities. Try a namespace or search term.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Type</th>
                </tr>
              </thead>
              <tbody>
                {nodes.map((n) => (
                  <tr key={n.id}>
                    <td>
                      <Link href={`/evidence?id=${encodeURIComponent(n.id)}`}>
                        <code>{n.id}</code>
                      </Link>
                    </td>
                    <td className="muted">{n.type}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </>
  );
}