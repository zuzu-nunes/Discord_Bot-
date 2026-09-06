import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { WebLanding } from "./WebLanding";

describe("WebLanding", () => {
  it("brands the page and offers both paths", () => {
    render(<WebLanding onGuest={() => {}} />);
    expect(screen.getByRole("heading", { name: /bot arcade/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in with discord/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /skip sign-in/i })).toBeInTheDocument();
  });

  it("leaves Discord sign-in disabled until it's built", () => {
    render(<WebLanding onGuest={() => {}} />);
    expect(screen.getByRole("button", { name: /sign in with discord/i })).toBeDisabled();
    expect(screen.getByText(/coming soon/i)).toBeInTheDocument();
  });

  it("says up front that browsing signed out is read-only", () => {
    render(<WebLanding onGuest={() => {}} />);
    expect(screen.getByText(/read-only/i)).toBeInTheDocument();
  });

  it("calls onGuest when sign-in is skipped", () => {
    const onGuest = vi.fn();
    render(<WebLanding onGuest={onGuest} />);
    fireEvent.click(screen.getByRole("button", { name: /skip sign-in/i }));
    expect(onGuest).toHaveBeenCalledTimes(1);
  });
});
