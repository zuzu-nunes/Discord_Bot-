"""Keno for the Discord Activity. Pure logic. Reuses the bot's KENO paytable."""

from __future__ import annotations

import random

from utils.ServerLeaderboard import (
    KENO_BOARD_SIZE,
    KENO_DRAW_COUNT,
    KENO_MAX_PICKS,
    KENO_PAYTABLE,
)


def play(bet: int, picks: list[int], rng: random.Random | None = None) -> dict:
    r = rng or random
    picks = sorted({int(p) for p in (picks or [])})
    if not (1 <= len(picks) <= KENO_MAX_PICKS):
        return {"ok": False, "error": f"Pick 1-{KENO_MAX_PICKS} numbers."}
    if any(p < 1 or p > KENO_BOARD_SIZE for p in picks):
        return {"ok": False, "error": f"Numbers must be 1-{KENO_BOARD_SIZE}."}

    draws = r.sample(range(1, KENO_BOARD_SIZE + 1), KENO_DRAW_COUNT)
    matches = len(set(picks) & set(draws))
    row = KENO_PAYTABLE[len(picks)]
    mult = row[matches] if matches < len(row) else 0
    payout = bet * mult
    return {
        "ok": True, "picks": picks, "draws": sorted(draws), "matches": matches,
        "multiplier": mult, "payout": payout, "net": payout - bet,
    }
