"""Single-roll Craps for the Discord Activity. Pure logic.

Two dice are rolled once; the player may place chips on multiple bet spots at
the same time (a real craps table). Each bet resolves independently against the
roll. This mirrors the ``!craps`` command's three bets at the SAME payouts
(over/under 7 pay 2x, exact 7 pays 5x) and adds the classic single-roll
proposition bets for variety.

Payouts are stated as TOTAL return multipliers (stake included), so a 2x bet
nets +1x on a win. House edges are baked into the multipliers below.

Bets
----
* ``under``    — total < 7        2x   (p=15/36, edge 16.7%)  [command parity]
* ``over``     — total > 7        2x   (p=15/36, edge 16.7%)  [command parity]
* ``seven``    — total == 7       5x   (p=6/36,  edge 16.7%)  [command parity]
* ``field``    — 3/4/9/10/11 2x; 2/12 3x   (edge ~5.6%)       [new]
* ``anycraps`` — 2/3/12           8x   (p=4/36,  edge 11.1%)  [new]
* ``yo``       — 11               16x  (p=2/36,  edge 11.1%)  [new]
* ``snake``    — 2 (double-1s)    30x  (p=1/36,  edge 16.7%)  [new]
* ``boxcars``  — 12 (double-6s)   30x  (p=1/36,  edge 16.7%)  [new]
"""

from __future__ import annotations

import random


def _field(total: int) -> int:
    if total in (3, 4, 9, 10, 11):
        return 2
    if total in (2, 12):
        return 3  # the single-2/single-12 field variant pays double
    return 0


# bet key -> (label, win-test returning TOTAL-return multiplier or 0, blurb)
BET_DEFS: dict[str, dict] = {
    "under":    {"label": "Under 7", "pays": "2×", "win": lambda t: 2 if t < 7 else 0,
                 "desc": "Dice total is 2-6"},
    "over":     {"label": "Over 7", "pays": "2×", "win": lambda t: 2 if t > 7 else 0,
                 "desc": "Dice total is 8-12"},
    "seven":    {"label": "Lucky 7", "pays": "5×", "win": lambda t: 5 if t == 7 else 0,
                 "desc": "Dice total is exactly 7"},
    "field":    {"label": "Field", "pays": "2×/3×", "win": _field,
                 "desc": "2,3,4,9,10,11,12 (2 & 12 pay 3×)"},
    "anycraps": {"label": "Any Craps", "pays": "8×", "win": lambda t: 8 if t in (2, 3, 12) else 0,
                 "desc": "Dice total is 2, 3 or 12"},
    "yo":       {"label": "Yo (11)", "pays": "16×", "win": lambda t: 16 if t == 11 else 0,
                 "desc": "Dice total is exactly 11"},
    "snake":    {"label": "Snake Eyes", "pays": "30×", "win": lambda t: 30 if t == 2 else 0,
                 "desc": "Double 1s (total 2)"},
    "boxcars":  {"label": "Boxcars", "pays": "30×", "win": lambda t: 30 if t == 12 else 0,
                 "desc": "Double 6s (total 12)"},
}

# Lightweight catalogue for the client (no lambdas).
BET_INFO = [
    {"key": k, "label": v["label"], "pays": v["pays"], "desc": v["desc"]}
    for k, v in BET_DEFS.items()
]

MAX_BETS_PER_ROLL = len(BET_DEFS)


def validate_bets(bets: dict) -> dict:
    """Normalize {bet_key: amount} → {ok, bets, total} or {ok: False, error}."""
    if not isinstance(bets, dict) or not bets:
        return {"ok": False, "error": "Place at least one bet."}
    clean: dict[str, int] = {}
    total = 0
    for key, amount in bets.items():
        if key not in BET_DEFS:
            return {"ok": False, "error": f"Unknown bet: {key}"}
        try:
            amt = int(amount)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Bet amounts must be whole numbers."}
        if amt <= 0:
            continue  # ignore empty spots
        clean[key] = amt
        total += amt
    if not clean:
        return {"ok": False, "error": "Place at least one bet."}
    return {"ok": True, "bets": clean, "total": total}


def play(bets: dict, rng: random.Random | None = None) -> dict:
    """Roll once and resolve every placed bet. ``bets`` is {bet_key: amount}.

    Returns dice, the per-bet breakdown, and aggregate wagered/payout/net.
    Validation errors come back as ``{"ok": False, "error": ...}``.
    """
    v = validate_bets(bets)
    if not v["ok"]:
        return v
    clean, total = v["bets"], v["total"]

    r = rng or random
    d1 = r.randint(1, 6)
    d2 = r.randint(1, 6)
    rolled = d1 + d2

    results = []
    payout_total = 0
    for key, amount in clean.items():
        defn = BET_DEFS[key]
        mult = defn["win"](rolled)
        payout = amount * mult
        payout_total += payout
        results.append({
            "type": key, "label": defn["label"], "amount": amount,
            "multiplier": mult, "payout": payout, "won": mult > 0,
        })

    return {
        "ok": True,
        "dice": [d1, d2],
        "total": rolled,
        "results": results,
        "wagered": total,
        "payout": payout_total,
        "net": payout_total - total,
    }
