/** Tip/recap boxes for Xtreme Hold'em. The bot reuses the prefix-command tip
 *  strings, which carry Discord markdown — render **bold** (and strip single
 *  *italics* markers) so they read cleanly in the activity. */
import { Fragment } from "react";

export function MdLite({ text }: { text: string }) {
  return (
    <>
      {text.split("\n").map((line, li) => (
        <Fragment key={li}>
          {li > 0 && <br />}
          {line.split("**").map((seg, i) =>
            i % 2 === 1 ? <b key={i}>{seg}</b> : <Fragment key={i}>{seg.replace(/\*/g, "")}</Fragment>
          )}
        </Fragment>
      ))}
    </>
  );
}

/** Title for the live/locked strategy tip.
 *
 *  Once a seat commits, the SERVER keeps handing back the tip that was on
 *  screen at commit time (`your_tip_locked`) while the table moves on to the
 *  next ante stage — so the title has to say which decision the advice belongs
 *  to, or a player reading 4x advice next to a 1x board thinks it's stale. */
export function tipTitle(stage?: string | null, locked?: boolean): string {
  const name = stage === "preflop" ? "Pre-Flop" : stage === "flop" ? "Flop" : stage === "river" ? "River" : "";
  const mult = stage === "preflop" ? "4x" : stage === "flop" ? "2x" : stage === "river" ? "1x" : "";
  if (locked && mult) return `🔒 Your ${mult} Read (${name})`;
  if (name) return `💡 ${name} Tip`;
  return "💡 Strategy Tip";
}

export function TipBox({ kind, title, text }: { kind: "tip" | "recap" | "strategy"; title: string; text?: string | null }) {
  if (!text) return null;
  return (
    <div className={`xth-tipbox ${kind}`}>
      <div className="xth-tipbox-title">{title}</div>
      <div className="xth-tipbox-body"><MdLite text={text} /></div>
    </div>
  );
}
