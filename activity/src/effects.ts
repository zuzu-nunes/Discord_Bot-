// Lightweight win/loss feedback effects — pure DOM (no libraries, so nothing to
// load through the proxy). Win = confetti burst; loss = red screen flash.

import { playSound } from "./sounds";

const CONFETTI_COLORS = ["#f2c94c", "#57f287", "#5865f2", "#eb459e", "#ffffff", "#ff5555"];

export function flashWin(): void {
  const wrap = document.createElement("div");
  wrap.className = "fx-confetti";
  for (let i = 0; i < 60; i++) {
    const p = document.createElement("div");
    p.className = "confetti-piece";
    p.style.left = `${Math.random() * 100}vw`;
    p.style.background = CONFETTI_COLORS[i % CONFETTI_COLORS.length];
    p.style.animationDelay = `${Math.random() * 0.4}s`;
    p.style.animationDuration = `${2 + Math.random() * 1.2}s`;
    wrap.appendChild(p);
  }
  document.body.appendChild(wrap);
  setTimeout(() => wrap.remove(), 3200);
}

export function flashLoss(): void {
  const el = document.createElement("div");
  el.className = "fx-loss";
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 950);
}

/** win=true → confetti, win=false → red flash, null/push → nothing.
    Sound rides along (globally mutable via the 🔊 button). */
export function celebrate(win: boolean | null): void {
  if (win === true) {
    flashWin();
    playSound("win");
  } else if (win === false) {
    flashLoss();
    playSound("lose");
  }
}
