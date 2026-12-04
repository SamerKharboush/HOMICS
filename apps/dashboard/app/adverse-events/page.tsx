import { api, isEngineNotAvailable } from "@/lib/api";
import { EngineUnavailable } from "@/components/EngineUnavailable";

export const dynamic = "force-dynamic";

export default async function AdverseEventsPage() {
  try {
    await api.pgxAdverseEvents();
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      return (
        <>
          <h1>Adverse-event Explorer</h1>
          <EngineUnavailable detail="The pharmacovigilance / ADE NLP engine is not available in-process yet. ADE NLP jobs run through the API; track them under Jobs." />
        </>
      );
    }
    throw err;
  }
  return (
    <>
      <h1>Adverse-event Explorer</h1>
      <p className="muted">ADE evidence is available.</p>
    </>
  );
}