import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { ErrorBoundary, ErrorScreen } from "./ErrorBoundary";

function Boom(): JSX.Element {
  throw new Error("kaboom in render");
}

describe("ErrorBoundary", () => {
  beforeEach(() => vi.spyOn(console, "error").mockImplementation(() => {}));
  afterEach(() => vi.restoreAllMocks());

  it("renders children normally when nothing throws", () => {
    render(
      <ErrorBoundary>
        <p>all good</p>
      </ErrorBoundary>,
    );
    expect(screen.getByText("all good")).toBeInTheDocument();
  });

  it("catches a render error and shows the error page with the message", () => {
    render(
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>,
    );
    expect(screen.getByRole("alert")).toBeInTheDocument();
    // The message appears both as the headline and inside the stack details.
    expect(screen.getAllByText(/kaboom in render/).length).toBeGreaterThan(0);
    // Recovery affordance is present.
    expect(screen.getByRole("button", { name: /reload/i })).toBeInTheDocument();
  });
});

describe("ErrorScreen", () => {
  it("shows the message, a timestamp, and reload/copy actions", () => {
    const at = new Date("2026-06-14T12:00:00Z");
    render(<ErrorScreen message="boot failed" details="stack trace here" at={at} />);
    expect(screen.getByText("boot failed")).toBeInTheDocument();
    expect(screen.getByText(/🕒/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reload/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /copy details/i })).toBeInTheDocument();
    // Technical details are available (collapsed).
    expect(screen.getByText("stack trace here")).toBeInTheDocument();
  });
});
