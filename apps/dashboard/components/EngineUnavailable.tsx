// Shared "engine not available yet" state (addendum §1: 501 engine_not_available
// must render a clear state, not an error crash).
export function EngineUnavailable({ detail }: { detail?: string }) {
  return (
    <div className="state-501" role="status">
      <strong>Engine not available yet.</strong>
      {detail ? <p className="muted">{detail}</p> : null}
      <p className="muted">
        This workspace is wired to the API, but its engine is not implemented
        in-process. Check back in a later milestone.
      </p>
    </div>
  );
}