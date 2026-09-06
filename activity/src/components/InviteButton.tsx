import { useState } from "react";
import type { Session } from "../discord";
import { inviteToActivity } from "../discord";

/** Pulls friends from THIS server into the current activity via Discord's
 * native invite dialog. Server-scoped by design (see inviteToActivity): it is
 * hidden entirely outside a server voice channel, and disabled (with a hint) in
 * local dev where there's no Discord client. Drop into a multiplayer lobby. */
export function InviteButton({ session, className }: { session: Session; className?: string }) {
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Never surface an invite outside a server (DM/Group DM) — the activity is
  // for one server only. In mock/dev mode keep it visible-but-disabled so the
  // placement can be checked while testing locally.
  if (!session.mock && !session.guildId) return null;

  function flash(text: string) {
    setMsg(text);
    window.setTimeout(() => setMsg(null), 2800);
  }

  async function onClick() {
    if (session.mock) {
      flash("Available inside Discord");
      return;
    }
    setBusy(true);
    const res = await inviteToActivity();
    setBusy(false);
    if (!res.ok) flash(res.reason);
  }

  return (
    <div className={`invite-wrap ${className ?? ""}`}>
      <button
        className="invite-btn"
        onClick={onClick}
        disabled={busy}
        title="Invite people from this server to play"
      >
        👥 Invite friends
      </button>
      {msg && <span className="invite-msg" role="status">{msg}</span>}
    </div>
  );
}
