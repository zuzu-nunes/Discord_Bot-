import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const HOME = window.location.href;

/** Load App with the boot conditions of a plain browser visit: no `frame_id` on
 *  the URL and no dev user, so neither the Discord SDK nor mock mode applies.
 *  Both are read at module load, hence the reset. */
async function loadApp({ devUser = "", search = "" } = {}) {
  vi.stubEnv("VITE_DEV_USER_ID", devUser);
  window.history.replaceState({}, "", `/${search}`);
  vi.resetModules();
  const { App } = await import("./App");
  return App;
}

afterEach(() => {
  window.history.replaceState({}, "", HOME);
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("App boot on the public web address", () => {
  it("shows the sign-in page instead of failing the Discord handshake", async () => {
    const App = await loadApp();
    render(<App />);
    expect(screen.getByRole("heading", { name: /bot arcade/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in with discord/i })).toBeDisabled();
    // No raw SDK error in sight — that dead end is what this replaces.
    expect(screen.queryByText(/couldn't start the arcade/i)).not.toBeInTheDocument();
  });

  it("skipping sign-in lands on the restricted guest home", async () => {
    const App = await loadApp();
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /skip sign-in/i }));

    expect(screen.getByText(/browsing signed out/i)).toBeInTheDocument();
    expect(screen.getByText("About the Bot")).toBeInTheDocument();
    expect(screen.queryByText("Blackjack")).not.toBeInTheDocument();
    expect(screen.queryByText("Shop")).not.toBeInTheDocument();
  });

  it("never shows the sign-in page for a real Discord launch", async () => {
    const App = await loadApp({ search: "?frame_id=abc&instance_id=i" });
    render(<App />);
    // The SDK handshake is attempted and fails (no Discord client behind the
    // iframe) — waited out so its state update lands inside act().
    await waitFor(() => expect(screen.getByText(/couldn't start the arcade/i)).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /skip sign-in/i })).not.toBeInTheDocument();
  });
});
