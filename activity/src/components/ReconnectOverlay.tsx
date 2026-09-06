/** Full-screen "reconnecting" veil shown over a WS game while its socket is
 * down and useReconnect is retrying. Keeps the game view underneath (so the
 * player doesn't lose their place) and offers a way out. */
export function ReconnectOverlay({ onLeave }: { onLeave?: () => void }) {
  return (
    <div className="reconnect-overlay" role="status" aria-live="polite">
      <div className="reconnect-card">
        <div className="spinner" aria-hidden />
        <strong>Reconnecting…</strong>
        <span className="reconnect-sub">Lost connection — trying to rejoin your game.</span>
        {onLeave && (
          <button className="reconnect-leave" onClick={onLeave}>
            Leave
          </button>
        )}
      </div>
    </div>
  );
}
