import { useEffect, useRef, useState } from "react";
import { getVersion } from "../api";

const POLL_MS = 90_000;

/** Polls the bot's /api/version (a hash of the deployed client build). It
 * captures the version this client loaded with, then on each poll compares the
 * live value; once they differ a new build has been deployed and the running
 * iframe is stale. Surfaces a small toast in the corner with a Refresh button
 * that hard-reloads to pick up the new assets. Silent on the "dev" sentinel
 * (mock/local dev serves the client from Vite, not the bot). */
export function UpdateToast() {
  const baseline = useRef<string | null>(null);
  const [stale, setStale] = useState(false);
  const [builtAt, setBuiltAt] = useState<string | null>(null);

  useEffect(() => {
    let active = true;

    async function check() {
      try {
        const { version, built_at } = await getVersion();
        if (!active || version === "dev") return;
        if (baseline.current === null) {
          baseline.current = version; // first reading = the build we're running
        } else if (version !== baseline.current) {
          setBuiltAt(built_at);
          setStale(true);
        }
      } catch {
        /* transient — try again next tick */
      }
    }

    check();
    const poll = window.setInterval(() => {
      if (!stale) check();
    }, POLL_MS);
    const onVis = () => {
      if (!document.hidden && !stale) check();
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      active = false;
      window.clearInterval(poll);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [stale]);

  if (!stale) return null;

  const when = builtAt
    ? new Date(builtAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : null;

  return (
    <div className="update-toast" role="status" aria-live="polite">
      <span className="update-toast-dot" aria-hidden="true" />
      <div className="update-toast-text">
        <strong>Update available</strong>
        {when && <span className="update-toast-sub">Built {when}</span>}
      </div>
      <button className="update-toast-btn" onClick={() => window.location.reload()}>
        Refresh
      </button>
    </div>
  );
}
