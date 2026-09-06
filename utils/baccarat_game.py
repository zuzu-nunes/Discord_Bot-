"""Punto Banco baccarat for the Discord Activity. Pure logic.

Standard player/banker third-card drawing rules; reuses calculate_baccarat_score.
Payouts (total return): player 2x (1:1), banker 1.95x (1:1 less 5% commission),
tie 9x (8:1). Player/Banker bets push on a tie.
"""

from __future__ import annotations

import random

from utils.casino_logic.cards import calculate_baccarat_score

RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["♠", "♥", "♦", "♣"]


def _banker_draws(bs: int, player_third_val: int | None) -> bool:
    """Standard banker third-card rule given banker score + player's drawn-card value."""
    if player_third_val is None:  # player stood
        return bs <= 5
    if bs <= 2:
        return True
    if bs == 3:
        return player_third_val != 8
    if bs == 4:
        return 2 <= player_third_val <= 7
    if bs == 5:
        return 4 <= player_third_val <= 7
    if bs == 6:
        return 6 <= player_third_val <= 7
    return False


def play(bet: int, side: str, rng: random.Random | None = None) -> dict:
    side = str(side).lower()
    if side not in ("player", "banker", "tie"):
        return {"ok": False, "error": "Bet must be player, banker, or tie."}
    r = rng or random
    deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
    r.shuffle(deck)
    player = [deck.pop(), deck.pop()]
    banker = [deck.pop(), deck.pop()]
    ps, bs = calculate_baccarat_score(player), calculate_baccarat_score(banker)

    if ps < 8 and bs < 8:  # no natural
        player_third_val = None
        if ps <= 5:
            card = deck.pop()
            player.append(card)
            player_third_val = calculate_baccarat_score([card])
        if _banker_draws(bs, player_third_val):
            banker.append(deck.pop())
        ps, bs = calculate_baccarat_score(player), calculate_baccarat_score(banker)

    winner = "player" if ps > bs else "banker" if bs > ps else "tie"

    if side == winner:
        if side == "player":
            net = bet
        elif side == "banker":
            net = round(bet * 0.95)
        else:
            net = bet * 8
    elif winner == "tie" and side in ("player", "banker"):
        net = 0  # push
    else:
        net = -bet

    return {
        "ok": True, "player": player, "banker": banker,
        "player_score": ps, "banker_score": bs, "winner": winner, "side": side,
        "outcome": "win" if net > 0 else ("push" if net == 0 else "loss"), "net": net,
    }
