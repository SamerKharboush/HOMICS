import { api, isEngineNotAvailable } from "@/lib/api";
import { EngineUnavailable } from "@/components/EngineUnavailable";

export const dynamic = "force-dynamic";

export default async function HccRiskPage() {
  try {
    await api.hccValidation("__probe__");
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      return (
        <>
          <h1>HCC Risk Research</h1>
          <EngineUnavailable detail="The HCC validation, risk-report and model-registry engines are not available in-process yet. Cohort, imaging, transcriptomics and training jobs run through the API; track them under Jobs. Model cards are available under Model Cards." />
        </>
      );
    }
    throw err;
  }
  return (
    <>
      <h1>HCC Risk Research</h1>
      <p className="muted">HCC engines are available.</p>
    </>
  );
}