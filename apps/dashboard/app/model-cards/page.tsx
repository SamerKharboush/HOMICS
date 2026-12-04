import { api, isEngineNotAvailable, type ModelCard } from "@/lib/api";
import { EngineUnavailable } from "@/components/EngineUnavailable";

export const dynamic = "force-dynamic";

export default async function ModelCardsPage() {
  let cards: ModelCard[] = [];
  try {
    const res = await api.modelCards();
    cards = res.items;
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      return (
        <>
          <h1>Model Cards</h1>
          <EngineUnavailable detail="The model-card endpoint is not available yet." />
        </>
      );
    }
    throw err;
  }

  return (
    <>
      <h1>Model Cards</h1>
      {cards.length === 0 ? (
        <p className="muted">No model cards yet.</p>
      ) : (
        cards.map((c) => (
          <div className="panel" key={c.id}>
            <h2 style={{ margin: "0 0 0.25rem", fontSize: "1.1rem" }}>
              {c.name} <span className="muted">v{c.version}</span>
            </h2>
            <p className="muted">
              {c.engine} · {c.task} · split: {c.split_protocol}
            </p>
            {c.metrics.length > 0 ? (
              <table>
                <thead>
                  <tr>
                    <th>Metric</th>
                    <th>Value</th>
                    <th>Provenance</th>
                  </tr>
                </thead>
                <tbody>
                  {c.metrics.map((m, i) => (
                    <tr key={i}>
                      <td>{m.name}</td>
                      <td>{m.value}</td>
                      <td className="muted">
                        {m.mlflow_run_id ? (
                          <>MLflow {m.mlflow_run_id}</>
                        ) : (
                          <>{m.citation}</>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
            <p className="muted" style={{ marginBottom: 0 }}>
              {c.intended_use}
            </p>
          </div>
        ))
      )}
    </>
  );
}