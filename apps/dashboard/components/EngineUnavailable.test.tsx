import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { EngineUnavailable } from "./EngineUnavailable";

afterEach(cleanup);

describe("EngineUnavailable (501 state)", () => {
  it("renders a clear not-available state, not a crash", () => {
    render(<EngineUnavailable detail="engine not implemented" />);
    expect(screen.getByText(/engine not available yet/i)).toBeTruthy();
    expect(screen.getByText("engine not implemented")).toBeTruthy();
  });
});