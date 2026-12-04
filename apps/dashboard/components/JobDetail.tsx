"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  ApiError,
  type Job,
  type LogRecord,
  type JobState,
} from "@/lib/api";

const TERMINAL: JobState[] = ["succeeded", "failed", "cancelled"];

export function JobDetail({ initialJob }: { initialJob: Job }) {
  const [job, setJob] = useState<Job>(initialJob);
  const [logs, setLogs] = useState<LogRecord[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const cursorRef = useRef<string | null>(null);

  const loadLogs = useCallback(async (jobId: string, cur: string | null) => {
    const res = await api.jobLogs(jobId, cur ?? undefined, 100);
    setLogs((prev) => (cur ? [...prev, ...res.items] : res.items));
    cursorRef.current = res.next_cursor;
    setCursor(res.next_cursor);
  }, []);

  // Poll the job to a terminal state (J1/J2: progress + stage while active).
  useEffect(() => {
    if (TERMINAL.includes(job.state)) return;
    let alive = true;
    const tick = async () => {
      try {
        const next = await api.job(job.id);
        if (alive) setJob(next);
      } catch {
        // transient; keep polling
      }
    };
    const id = setInterval(tick, 1500);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [job.id, job.state]);

  // Initial log page.
  useEffect(() => {
    loadLogs(initialJob.id, null).catch(() => {});
  }, [initialJob.id, loadLogs]);

  const onCancel = async () => {
    setBusy(true);
    setActionError(null);
    try {
      const next = await api.cancelJob(job.id);
      setJob(next);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Cancel failed.");
    } finally {
      setBusy(false);
    }
  };

  const onResume = async () => {
    setBusy(true);
    setActionError(null);
    try {
      const next = await api.resumeJob(job.id);
      window.location.href = `/jobs/${next.id}`;
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Resume failed.");
      setBusy(false);
    }
  };

  const failed = job.state === "failed";

  return (
    <>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1.1rem" }}>
          <code>{job.id}</code>
        </h2>
        <p className="muted">
          {job.kind} · state: <strong>{job.state}</strong> · stage: {job.stage}
        </p>
        <div
          className="progress"
          role="progressbar"
          aria-valuenow={job.progress}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="job progress"
        >
          <span style={{ width: `${job.progress}%` }} />
        </div>
        <p className="muted">{job.progress}%</p>

        {failed && job.error ? (
          <div className="error-box">
            {job.error.code}: {job.error.message}
            {job.error.job_id ? ` (job ${job.error.job_id})` : ""}
          </div>
        ) : null}

        {actionError ? <div className="error-box">{actionError}</div> : null}

        <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem" }}>
          {!TERMINAL.includes(job.state) || job.state === "cancelling" ? (
            <button className="danger" onClick={onCancel} disabled={busy}>
              Cancel
            </button>
          ) : null}
          {failed || job.state === "cancelled" ? (
            <button onClick={onResume} disabled={busy}>
              Resume
            </button>
          ) : null}
        </div>
      </div>

      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1.1rem" }}>Logs</h2>
        <div className="logs">
          {logs.length === 0 ? (
            <span className="muted">No logs.</span>
          ) : (
            logs.map((l) => (
              <div key={l.seq}>
                <span className="muted">[{l.seq}]</span> {l.message}
              </div>
            ))
          )}
        </div>
        {cursor ? (
          <button
            style={{ marginTop: "0.5rem" }}
            onClick={() => loadLogs(job.id, cursorRef.current)}
          >
            Load more
          </button>
        ) : null}
      </div>
    </>
  );
}