"""Plinko for the Discord Activity. Pure logic.

A ball falls through 8 peg rows; each row nudges it left or right. The final
slot (0-8 = number of rights) maps to a total-return multiplier (edges high,
centre low). The path is returned so the client can animate the drop.

Three risk levels (mirroring the ``!plinko`` command's low/medium/high), each
with its own symmetric 9-bucket payout table tuned against the binomial
landing distribution of 8 rows so the return-to-player lands in standard
casino territory:
    low    ~97.6% RTP — gentle swings, max 3x
    medium ~93.5% RTP — the default, max 8x
    high   ~91.4% RTP — boom-or-bust, 22x edges
"""

from __future__ import annotations

import random

ROWS = 8

RISK_LEVELS: dict[str, dict] = {
    "low":    {"label": "Low Risk",    "multipliers": (3, 1.5, 1.2, 1.05, 0.5, 1.05, 1.2, 1.5, 3)},
    "medium": {"label": "Medium Risk", "multipliers": (8, 2.5, 1.3, 0.8, 0.3, 0.8, 1.3, 2.5, 8)},
    "high":   {"label": "High Risk",   "multipliers": (22, 4, 1.2, 0.4, 0.2, 0.4, 1.2, 4, 22)},
}
DEFAULT_RISK = "medium"

# Back-compat: the bare multiplier table some callers/tests import directly.
MULTIPLIERS = list(RISK_LEVELS[DEFAULT_RISK]["multipliers"])


def play(bet: int, rng: random.Random | None = None, risk: str = DEFAULT_RISK) -> dict:
    r = rng or random
    level = RISK_LEVELS.get(risk, RISK_LEVELS[DEFAULT_RISK])
    risk_key = risk if risk in RISK_LEVELS else DEFAULT_RISK
    mults = level["multipliers"]
    path = ["R" if r.random() < 0.5 else "L" for _ in range(ROWS)]
    slot = path.count("R")
    mult = mults[slot]
    payout = round(bet * mult)
    return {
        "path": path, "slot": slot, "multiplier": mult,
        "payout": payout, "net": payout - bet,
        "risk": risk_key, "multipliers": list(mults),
    }
