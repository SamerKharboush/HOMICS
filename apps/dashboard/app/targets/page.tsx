import Link from "next/link";
import { api, isEngineNotAvailable } from "@/lib/api";
import { EngineUnavailable } from "@/components/EngineUnavailable";

export const dynamic = "force-dynamic";

export default async function TargetsPage() {
  // The dossier store is engine_not_available; the nomination flow is a job.
  try {
    await api.target("__probe__");
  } catch (err) {
    if (isEngineNotAvailable(err)) {
      return (
        <>
          <h1>Target Discovery</h1>
          <EngineUnavailable detail="The target dossier store is not available in-process yet. Nominations run as jobs; track them under Jobs." />
          <p className="muted">
            <Link href="/jobs" style={{ color: "var(--accent)" }}>
              Go to Jobs
            </Link>
          </p>
        </>
      );
    }
  }
  return (
    <>
      <h1>Target Discovery</h1>
      <p className="muted">Dossiers are available.</p>
    </>
  );
}