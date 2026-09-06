"""Single-bet horse race for the Discord Activity. Pure logic.

Pick a horse; the server picks the winner weighted by each horse's win chance
(favorites win more, longshots pay more). Payout = bet * the picked horse's odds
on a win. Weights are tuned so every horse carries a house edge.
"""

from __future__ import annotations

import random

HORSES = [
    {"id": 1, "name": "Thunder", "emoji": "🐎", "odds": 2, "weight": 40},
    {"id": 2, "name": "Blaze", "emoji": "🐴", "odds": 3, "weight": 28},
    {"id": 3, "name": "Comet", "emoji": "🦄", "odds": 5, "weight": 17},
    {"id": 4, "name": "Shadow", "emoji": "🏇", "odds": 8, "weight": 10},
    {"id": 5, "name": "Lucky", "emoji": "🫏", "odds": 15, "weight": 5},
]
HORSES_BY_ID = {h["id"]: h for h in HORSES}

# Live-derby winner weights — deliberately separate from the solo game's
# ``weight`` field. The solo game's steep spread (Thunder 40%) exists to bake a
# house edge into its fixed odds (payout = bet * odds). But the derby is
# PARI-MUTUEL — winners split the actual pool pro-rata and the per-horse ``odds``
# are cosmetic there, so that same 40% just made the favorite win ~2 of every 5
# races with no payout counterbalance ("Thunder always wins"). Here the spread is
# compressed to a gentle gradient that keeps the favorite→longshot ordering
# (matching the displayed odds) without letting any single horse dominate.
DERBY_WEIGHTS = {1: 26, 2: 23, 3: 20, 4: 17, 5: 14}


def run_race(rng: random.Random | None = None) -> dict:
    """Run one shared race (no bet attached): weighted winner + a finish order
    for the live pari-mutuel derby's animation. The winner is drawn from the
    flatter ``DERBY_WEIGHTS`` spread (not the solo game's house-edge weights);
    the rest finish in weighted random order."""
    r = rng or random
    winner = r.choices(HORSES, weights=[DERBY_WEIGHTS[h["id"]] for h in HORSES], k=1)[0]
    rest = [h for h in HORSES if h["id"] != winner["id"]]
    order = [winner]
    while rest:
        nxt = r.choices(rest, weights=[DERBY_WEIGHTS[h["id"]] for h in rest], k=1)[0]
        order.append(nxt)
        rest.remove(nxt)
    return {
        "winner_id": winner["id"],
        "winner_name": winner["name"],
        "finish_order": [h["id"] for h in order],
    }


def race(bet: int, pick: int, rng: random.Random | None = None) -> dict:
    r = rng or random
    pick = int(pick)
    if pick not in HORSES_BY_ID:
        return {"ok": False, "error": "Unknown horse."}
    winner = r.choices(HORSES, weights=[h["weight"] for h in HORSES], k=1)[0]
    picked = HORSES_BY_ID[pick]
    won = winner["id"] == pick
    payout = bet * picked["odds"] if won else 0
    return {
        "ok": True,
        "won": won,
        "pick": pick,
        "winner_id": winner["id"],
        "winner_name": winner["name"],
        "odds": picked["odds"],
        "payout": payout,
        "net": payout - bet,
    }
