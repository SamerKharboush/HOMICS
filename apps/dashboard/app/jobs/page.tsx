import Link from "next/link";
import { api, type Job } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function JobsPage() {
  let jobs: Job[] = [];
  let error: string | undefined;
  try {
    const res = await api.jobs();
    jobs = res.items;
  } catch (err) {
    error = err instanceof Error ? err.message : "Failed to load jobs.";
  }

  return (
    <>
      <h1>Jobs</h1>
      {error ? <div className="error-box">{error}</div> : null}
      {jobs.length === 0 && !error ? (
        <p className="muted">No jobs yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Kind</th>
              <th>State</th>
              <th>Stage</th>
              <th>Progress</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((j) => (
              <tr key={j.id}>
                <td>
                  <Link href={`/jobs/${j.id}`}>
                    <code>{j.id}</code>
                  </Link>
                </td>
                <td>{j.kind}</td>
                <td>{j.state}</td>
                <td className="muted">{j.stage}</td>
                <td>{j.progress}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}