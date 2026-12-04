import { afterEach, describe, expect, it } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { Banner } from "./Banner";

afterEach(cleanup);

describe("Banner", () => {
  it("shows the research-only disclaimer on every page", () => {
    render(<Banner />);
    expect(
      screen.getByText(/Research and decision support only — not for diagnosis/i),
    ).toBeTruthy();
  });
});