import { api, isEngineNotAvailable } from "@/lib/api";
import { EngineUnavailable } from "@/components/EngineUnavailable";

export const dynamic = "force-dynamic";

export default async function AtlasPage() {
  try {
    const cellTypes = await api.scrnaCellTypes();
    return (
      <>
        <h1>Single-cell Atlas</h1>
        <div className="panel">
          <pre>{JSON.stringify(cellTypes, null, 2)}</pre>
        </div>
      </>
    );
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      return (
        <>
          <h1>Single-cell Atlas</h1>
          <EngineUnavailable detail="Cell-type and pathway atlases are not exposed in-process yet. You can still submit scRNA jobs from the API." />
        </>
      );
    }
    throw err;
  }
}