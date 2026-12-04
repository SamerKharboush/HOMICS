import { api, ApiError } from "@/lib/api";
import { JobDetail } from "@/components/JobDetail";

export const dynamic = "force-dynamic";

export default async function JobPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  let job;
  try {
    job = await api.job(id);
  } catch (err) {
    const msg = err instanceof ApiError ? err.message : "Job not found.";
    return (
      <>
        <h1>Job</h1>
        <div className="error-box">{msg}</div>
      </>
    );
  }
  return (
    <>
      <h1>Job</h1>
      <JobDetail initialJob={job} />
    </>
  );
}