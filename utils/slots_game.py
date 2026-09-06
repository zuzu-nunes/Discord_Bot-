"""Single-spin slot machine for the Discord Activity. Pure logic.

Three reels; pays on three-of-a-kind (per-symbol multiplier) or two cherries.
"for 1" payout, so net = payout - bet.
"""

from __future__ import annotations

import random

SYMBOLS = ["🍒", "🍋", "🔔", "⭐", "💎", "7️⃣"]
WEIGHTS = [30, 25, 18, 12, 8, 4]
THREE_OF_A_KIND = {"🍒": 5, "🍋": 8, "🔔": 12, "⭐": 25, "💎": 50, "7️⃣": 100}


def evaluate(reels: list[str], bet: int) -> dict:
    if reels[0] == reels[1] == reels[2]:
        mult = THREE_OF_A_KIND.get(reels[0], 0)
    elif reels.count("🍒") == 2:
        mult = 2
    else:
        mult = 0
    payout = bet * mult
    return {"reels": reels, "multiplier": mult, "payout": payout, "net": payout - bet}


def spin(bet: int, rng: random.Random | None = None) -> dict:
    r = rng or random
    reels = [r.choices(SYMBOLS, weights=WEIGHTS, k=1)[0] for _ in range(3)]
    return evaluate(reels, bet)
