import { useState } from "react";
import { forfeitGame } from "../api";
import { ConfirmDialog } from "./ConfirmDialog";

/**
 * Guards a game screen's Back button. When a wagered hand is in progress,
 * pressing back opens a forfeit confirmation instead of leaving immediately.
 * Confirming settles the held stake as a loss (via the forfeit endpoint, when
 * a `game` key is given) and then navigates back; cancelling resumes play.
 *
 * When nothing is in limbo (single-shot games, or a hand not yet dealt) back
 * is a plain passthrough — no prompt.
 *
 * Returns `requestBack` (wire to the Back button) and `dialog` (render in the
 * component tree). Must be called unconditionally at the top of the component.
 */
export function useBackGuard(opts: {
  inProgress: boolean;
  onBack: () => void;
  game?: string; // forfeit game key; omit for WS games that settle on leave
  committed?: number; // best-effort stake, shown in the warning
  message?: string;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  function requestBack() {
    if (opts.inProgress) setOpen(true);
    else opts.onBack();
  }

  async function confirm() {
    setBusy(true);
    try {
      if (opts.game) await forfeitGame(opts.game);
    } catch {
      /* settle is best-effort — leave regardless */
    }
    opts.onBack();
  }

  const stake = opts.committed && opts.committed > 0 ? `${opts.committed.toLocaleString()} Bucks` : "current bet";
  const dialog = open ? (
    <ConfirmDialog
      title="Forfeit your bet?"
      message={opts.message ?? `Leaving now forfeits your ${stake} — it counts as a loss.`}
      confirmLabel={busy ? "Leaving…" : "Forfeit & leave"}
      cancelLabel="Keep playing"
      danger
      busy={busy}
      onConfirm={confirm}
      onCancel={() => setOpen(false)}
    />
  ) : null;

  return { requestBack, dialog };
}
