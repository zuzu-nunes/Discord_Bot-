// Shared {rank, suit} card renderer (reuses the .pcard styles).

import { useEffect } from "react";
import { playSoundThrottled } from "../sounds";

export interface CardT {
  rank: string;
  suit: string;
}

export function PlayingCard({ card }: { card: CardT }) {
  const faceUp = !!card && card.rank !== "?";
  // A face card mounting = a card being dealt/revealed (rows remount cards
  // keyed by rank+suit). Throttled so a whole row reads as one quick shuffle.
  useEffect(() => {
    if (faceUp) playSoundThrottled("deal", 120);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!faceUp) return <span className="pcard back">🂠</span>;
  const red = card.suit === "♥" || card.suit === "♦";
  return <span className={`pcard ${red ? "red" : ""}`}>{card.rank}{card.suit}</span>;
}
