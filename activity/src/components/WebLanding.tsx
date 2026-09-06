import "./webLanding.css";

/** Discord's wordmark glyph, inlined so the sign-in button needs no network
 *  request (the arcade is served through one tunnel with a strict CSP). */
function DiscordMark() {
  return (
    <svg className="wl-discord-mark" viewBox="0 0 127.14 96.36" aria-hidden focusable="false">
      <path
        fill="currentColor"
        d="M107.7 8.07A105.15 105.15 0 0 0 81.47 0a72.06 72.06 0 0 0-3.36 6.83 97.68 97.68 0 0 0-29.11 0A72.37 72.37 0 0 0 45.64 0a105.89 105.89 0 0 0-26.25 8.09C2.79 32.65-1.71 56.6.54 80.21a105.73 105.73 0 0 0 32.17 16.15 77.7 77.7 0 0 0 6.89-11.11 68.42 68.42 0 0 1-10.85-5.18c.91-.66 1.8-1.34 2.66-2a75.57 75.57 0 0 0 64.32 0c.87.71 1.76 1.39 2.66 2a68.68 68.68 0 0 1-10.87 5.19 77 77 0 0 0 6.89 11.1 105.25 105.25 0 0 0 32.19-16.14c2.64-27.38-4.51-51.11-18.9-72.15ZM42.45 65.69C36.18 65.69 31 60 31 53s5-12.74 11.43-12.74S54 46 53.89 53s-5.05 12.69-11.44 12.69Zm42.24 0C78.41 65.69 73.25 60 73.25 53s5-12.74 11.44-12.74S96.23 46 96.12 53s-5.04 12.69-11.43 12.69Z"
      />
    </svg>
  );
}

/**
 * Sign-in page for the arcade's public web address.
 *
 * The arcade is a Discord Activity: the Embedded App SDK needs the `frame_id`
 * the Discord client puts on the iframe URL, so opening the site directly can't
 * sign anyone in — it used to just fail the boot with a raw SDK error. This is
 * the front door instead: brand, a (not-yet-built) Discord sign-in, and a way to
 * look around without an account.
 */
export function WebLanding({ onGuest }: { onGuest: () => void }) {
  return (
    <div className="wl">
      <div className="wl-glow" aria-hidden />
      <main className="wl-card">
        <span className="wl-emoji" aria-hidden>🎰</span>
        <h1 className="wl-word">BOT ARCADE</h1>
        <div className="wl-suit" aria-hidden>
          <span>♠</span><span>♥</span><span>♦</span><span>♣</span>
        </div>
        <p className="wl-tag">
          Casino games, an economy, a 3D casino floor you can walk with friends —
          all inside Discord.
        </p>

        <button className="wl-btn wl-btn-discord" disabled title="Not available yet">
          <DiscordMark />
          Sign in with Discord
        </button>
        <p className="wl-soon">Web sign-in is coming soon.</p>

        <button className="wl-btn wl-btn-ghost" onClick={onGuest}>
          Skip sign-in →
        </button>

        <p className="wl-note">
          Browsing signed out is read-only. Playing, your wallet and everything
          social need the activity launched from a voice channel in the server.
        </p>
      </main>
      <footer className="wl-foot">🔒 We never see your Discord password.</footer>
    </div>
  );
}
