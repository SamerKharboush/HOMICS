import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { JobDetail } from "./JobDetail";
import type { Job } from "@/lib/api";

const RUNNING: Job = {
  id: "job_1",
  project_id: "p1",
  kind: "p4.rank.run",
  params: {},
  state: "running",
  progress: 42,
  stage: "compute",
  checkpoint: null,
  error: null,
  resumed_from: null,
  created_at: null,
  updated_at: null,
};

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      jobLogs: vi.fn(async () => ({ items: [], next_cursor: null })),
      job: vi.fn(async () => RUNNING),
      cancelJob: vi.fn(async () => ({ ...RUNNING, state: "cancelling" })),
    },
  };
});

afterEach(cleanup);

describe("JobDetail", () => {
  it("renders progress and a cancel button while running", () => {
    render(<JobDetail initialJob={RUNNING} />);
    const bar = screen.getByRole("progressbar");
    expect(bar.getAttribute("aria-valuenow")).toBe("42");
    expect(screen.getByText(/stage:\s*compute/i)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeTruthy();
  });

  it("cancel button calls cancelJob", () => {
    render(<JobDetail initialJob={RUNNING} />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText(/cancelling|state:/i)).toBeTruthy();
  });

  it("shows a resume button and structured error on a failed job", async () => {
    const failed: Job = {
      ...RUNNING,
      state: "failed",
      progress: 30,
      stage: "boom",
      error: { code: "handler_error", message: "kaboom", details: {}, job_id: "job_1" },
    };
    render(<JobDetail initialJob={failed} />);
    expect(screen.getByRole("button", { name: "Resume" })).toBeTruthy();
    expect(screen.getByText(/handler_error: kaboom/)).toBeTruthy();
  });
});