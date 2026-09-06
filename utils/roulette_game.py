"""European (single-zero) roulette for the Discord Activity. Pure logic.

Supported bets (total-return multipliers): straight number (36), red/black/
even/odd/low/high (2), dozen (3).
"""

from __future__ import annotations

import random

RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def color_of(n: int) -> str:
    if n == 0:
        return "green"
    return "red" if n in RED else "black"


def _wins(bet_type: str, value, n: int) -> tuple[bool, int]:
    """Return (win, total_return_multiplier)."""
    if bet_type == "straight":
        return (n == int(value), 36)
    if bet_type == "red":
        return (color_of(n) == "red", 2)
    if bet_type == "black":
        return (color_of(n) == "black", 2)
    if bet_type == "even":
        return (n != 0 and n % 2 == 0, 2)
    if bet_type == "odd":
        return (n != 0 and n % 2 == 1, 2)
    if bet_type == "low":
        return (1 <= n <= 18, 2)
    if bet_type == "high":
        return (19 <= n <= 36, 2)
    if bet_type == "dozen":
        d = int(value)
        lo = (d - 1) * 12 + 1
        return (lo <= n <= lo + 11, 3)
    return (False, 0)


EVEN_MONEY = {"red", "black", "even", "odd", "low", "high"}


def play(bet: int, bet_type: str, value=None, rng: random.Random | None = None) -> dict:
    bet_type = str(bet_type).lower()
    if bet_type == "straight":
        try:
            value = int(value)
        except (TypeError, ValueError):
            return {"ok": False, "error": "straight bet needs a number 0-36"}
        if not 0 <= value <= 36:
            return {"ok": False, "error": "number must be 0-36"}
    elif bet_type == "dozen":
        try:
            value = int(value)
        except (TypeError, ValueError):
            return {"ok": False, "error": "dozen must be 1, 2, or 3"}
        if value not in (1, 2, 3):
            return {"ok": False, "error": "dozen must be 1, 2, or 3"}
    elif bet_type not in EVEN_MONEY:
        return {"ok": False, "error": "unknown bet type"}

    r = rng or random
    n = r.randint(0, 36)
    win, mult = _wins(bet_type, value, n)
    net = bet * mult - bet if win else -bet
    return {
        "ok": True, "number": n, "color": color_of(n), "bet_type": bet_type, "value": value,
        "win": win, "outcome": "win" if win else "loss", "net": net,
    }
