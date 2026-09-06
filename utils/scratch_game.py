"""Scratch card game for the Discord Activity. Pure logic.

Wraps the existing pre-determined grid generators (utils/scratch_math) and the
command's payout math (cogs/casino_views/skill_views._end_game) into one
``play(tier, bet)`` call so the activity has full parity with ``!scratch`` —
all tiers, all three game types (matching / bingo / quick-rip). The grid is a
presentation layer over a result that's already decided; the activity client
just animates the scratch-off of a known grid.

No buffs/balances here — the cog applies the winnings multiplier (to positive
net) and audits, exactly like the other visual games.
"""

from __future__ import annotations

import random

from utils.ServerLeaderboard import SCRATCH_TIERS, SCRATCH_BINGO_PAYOUTS
from utils.scratch_math import (
    generate_matching_grid, generate_bingo_grid, generate_quick_rip_grid,
)


def tier_catalogue() -> list[dict]:
    """Lightweight tier list for the picker UI (no internal weights/probs)."""
    out = []
    for key, t in SCRATCH_TIERS.items():
        out.append({
            "key": key,
            "game_type": t.get("game_type", "matching"),
            "min_bet": t["min_bet"],
            "max_bet": t["max_bet"],
            "win_chance": t.get("win_chance", 0.0),
            "theme": t.get("theme", ""),
            "grid_size": t.get("grid_size", 9),
            "wilds": t.get("wilds", 0),
        })
    return out


def play(tier_key: str, bet: int, rng: random.Random | None = None) -> dict:
    r = rng or random
    tier = SCRATCH_TIERS.get(tier_key)
    if not tier:
        return {"ok": False, "error": "Unknown scratch tier."}
    try:
        bet = int(bet)
    except (TypeError, ValueError):
        return {"ok": False, "error": "bet must be an integer"}
    if bet < tier["min_bet"]:
        return {"ok": False, "error": f"Minimum bet for this tier is {tier['min_bet']:,}."}
    if bet > tier["max_bet"]:
        return {"ok": False, "error": f"Maximum bet for this tier is {tier['max_bet']:,}."}

    game_type = tier.get("game_type", "matching")
    pmult = tier.get("paytable_mult", 1.0)
    win_lines: list[dict] = []
    raw_total = 0
    extra: dict = {}

    if game_type == "bingo":
        out = generate_bingo_grid(r, tier)
        grid = out["grid"]
        lines = out.get("lines", 0)
        extra = {"lines": lines, "grid_size": tier.get("grid_size", 16)}
        if lines > 0:
            payout_mult = SCRATCH_BINGO_PAYOUTS.get(lines, SCRATCH_BINGO_PAYOUTS[max(SCRATCH_BINGO_PAYOUTS)])
            raw_total = int(bet * payout_mult)
            win_lines.append({"label": f"{lines} line{'s' if lines > 1 else ''}", "mult": payout_mult, "payout": raw_total})

    elif game_type == "quick_rip":
        out = generate_quick_rip_grid(r, tier)
        grid = out["grid"]
        strip_wins = out.get("strip_wins", [])
        for sym, base_mult, strip_idx in strip_wins:
            eff = base_mult * pmult
            sp = int(eff * bet / 3)
            raw_total += sp
            win_lines.append({"label": f"Strip {strip_idx + 1}: {sym}", "symbol": sym,
                              "mult": round(eff, 2), "payout": sp, "strip": strip_idx})
        extra = {"win_strips": [si for _, _, si in strip_wins], "grid_size": 9}

    else:  # matching (bronze / silver / gold / diamond / cosmic / platinum)
        out = generate_matching_grid(r, tier)
        grid = out["grid"]
        wins = out.get("wins", [])
        all_match = out.get("all_match", False)
        amb = tier.get("all_match_bonus", 0) if all_match else 0
        for sym, base_mult in wins:
            eff = base_mult * pmult
            if amb:
                eff *= amb
            sp = int(bet * eff)
            raw_total += sp
            win_lines.append({"label": f"3× {sym}", "symbol": sym, "mult": round(eff, 2), "payout": sp})
        extra = {"all_match": all_match, "win_symbols": [s for s, _ in wins],
                 "grid_size": tier.get("grid_size", 9)}

    payout = raw_total
    net = payout - bet
    return {
        "ok": True, "tier": tier_key, "game_type": game_type,
        "grid": grid, "bet": bet, "payout": payout, "net": net,
        "won": net > 0, "win_lines": win_lines, **extra,
    }
