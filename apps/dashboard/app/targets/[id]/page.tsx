import { api, isEngineNotAvailable, type EvidenceEdge } from "@/lib/api";
import { EngineUnavailable } from "@/components/EngineUnavailable";

export const dynamic = "force-dynamic";

function ProvenanceCell({ edge }: { edge: EvidenceEdge }) {
  const p = edge.provenance;
  return (
    <span className="muted">
      {p.source_id} · {p.evidence_type}
      {p.source_url ? (
        <>
          {" · "}
          <a href={p.source_url} style={{ color: "var(--accent)" }}>
            source
          </a>
        </>
      ) : null}
    </span>
  );
}

export default async function TargetDossierPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;

  let dossierUnavailable = false;
  let dossierDetail: string | undefined;
  try {
    await api.target(id);
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      dossierUnavailable = true;
      dossierDetail = "The target dossier store is not available in-process yet.";
    } else {
      throw err;
    }
  }

  let edges: EvidenceEdge[] = [];
  let evidenceError: string | undefined;
  try {
    const res = await api.targetEvidence(id);
    edges = res.edges;
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      evidenceError = "Evidence lookup is not available yet.";
    } else {
      evidenceError = err instanceof Error ? err.message : "Evidence lookup failed.";
    }
  }

  return (
    <>
      <h1>Target dossier — {id}</h1>
      {dossierUnavailable ? <EngineUnavailable detail={dossierDetail} /> : null}

      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1.1rem" }}>Evidence edges</h2>
        {evidenceError ? (
          <p className="muted">{evidenceError}</p>
        ) : edges.length === 0 ? (
          <p className="muted">No evidence edges reference this target.</p>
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
                    <code>{e.source}</code>
                  </td>
                  <td>{e.relation}</td>
                  <td>
                    <code>{e.target}</code>
                  </td>
                  <td>
                    <ProvenanceCell edge={e} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}