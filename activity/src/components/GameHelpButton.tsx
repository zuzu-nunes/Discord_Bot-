import { useEffect, useState } from "react";
import type { Screen } from "../App";
import { findHelpItem } from "../help/helpData";

// Maps a game Screen to its display name in the help guide. Only screens listed
// here get the in-game "?" button; utility screens (home/bank/shop/…) don't.
const SCREEN_HELP: Partial<Record<Screen, string>> = {
  coinflip: "Coin Flip", blackjack: "Blackjack", videopoker: "Video Poker",
  poker: "Texas Hold'em", xtreme: "Xtreme Hold'em", war: "War", baccarat: "Baccarat",
  roulette: "Roulette", keno: "Keno", plinko: "Plinko", craps: "Craps", scratch: "Scratch Cards", mines: "Mines",
  slots: "Slots", highlow: "High-Low", horserace: "Horse Race", driving: "Driving Sim",
  quests: "Quests", pets: "Pets", trivia: "Trivia", wavelength: "Wavelength",
  wordle: "Wordle", rummy: "Gin Rummy", cribbage: "Cribbage", risk: "Risk",
  liarsdice: "Liar's Dice", battleship: "Battleship", imposter: "Imposter",
  apologies: "Apologies",
  codenames: "Codenames", gauntlet: "The Gauntlet", pokertourney: "Poker Sit-n-Go",
  pettourney: "Pet Tournament", derby: "Live Derby", tower: "The Tower",
  solitaire: "Solitaire", p2048: "2048", crossy: "Crossy Bucks",
};

/** Fixed "?" button shown on game screens; opens a modal with that game's
 * guide entry (same content as the Help screen). */
export function GameHelpButton({ screen }: { screen: Screen }) {
  const [open, setOpen] = useState(false);
  const item = SCREEN_HELP[screen] ? findHelpItem(SCREEN_HELP[screen]!) : undefined;

  // Close on Escape; reset when leaving the screen.
  useEffect(() => setOpen(false), [screen]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  if (!item) return null;

  return (
    <>
      <button className="help-fab" title={`How to play: ${item.name}`} aria-label="How to play" onClick={() => setOpen(true)}>
        ?
      </button>
      {open && (
        <div className="modal-backdrop" onClick={() => setOpen(false)}>
          <div className="modal help-modal" role="dialog" aria-label={`How to play ${item.name}`} onClick={(e) => e.stopPropagation()}>
            <h3 className="modal-title">{item.emoji ? `${item.emoji} ` : ""}How to play — {item.name}</h3>
            <p className="modal-msg">{item.desc}</p>
            {item.tip && <p className="help-modal-tip">💡 {item.tip}</p>}
            <div className="modal-actions">
              <button className="modal-confirm" onClick={() => setOpen(false)}>Got it</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
