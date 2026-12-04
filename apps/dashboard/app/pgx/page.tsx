import { api, isEngineNotAvailable } from "@/lib/api";
import { EngineUnavailable } from "@/components/EngineUnavailable";

export const dynamic = "force-dynamic";

export default async function PgXPage() {
  try {
    await api.pgxAlleles();
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      return (
        <>
          <h1>Pharmacogenomics</h1>
          <EngineUnavailable detail="The PGx star-allele, diplotype, phenotype and population engines are not available in-process yet. PGx cohort and calling jobs run through the API; track them under Jobs." />
        </>
      );
    }
    throw err;
  }
  return (
    <>
      <h1>Pharmacogenomics</h1>
      <p className="muted">PGx engines are available.</p>
    </>
  );
}