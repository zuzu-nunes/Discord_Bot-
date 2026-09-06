"""Single-player (vs house) Xtreme Hold'em engine for the Discord Activity.

This is an Ultimate-Texas-Hold'em-style game that REUSES the bot's existing
rules: hand evaluation via ``utils.casino_logic.poker_hands.evaluate_holdem_hand``
and the Ante/Blind/Play/Trips paytables defined in ``utils.ServerLeaderboard`` —
so the Activity version and the prefix-command version share the same maths.

Pure game logic (no networking / no balance changes); the cog wires money +
per-user state. Money model: stake = Ante + Blind (equal) + optional Trips is
committed at deal; the Play bet (4x/2x/1x ante) is committed at the play
decision; the round net is computed at resolve.
"""

from __future__ import annotations

import random

from utils.casino_logic.poker_hands import evaluate_holdem_hand
from utils.casino_logic.side_bets import (
    evaluate_hole_card_bonus,
    flop_qualifies_for_spin,
    hole_cards_are_pair,
)
from utils.ServerLeaderboard import (
    XTREME_HOLDEM_BLIND_PAYTABLE,
    XTREME_HOLDEM_TRIPS_PAYTABLE,
    XTREME_HOLDEM_SPADES_PAYTABLE,
    XTREME_HOLDEM_WHEEL_SEGMENTS,
    XTREME_HOLDEM_SPIN_SEGMENTS,
)

RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["♠", "♥", "♦", "♣"]
SPADE = "♠"

# Play bet multiple of the ante, by the phase at which the player commits.
PLAY_MULT = {"preflop": 4, "flop": 2, "river": 1}
PLAY_DECISION = {"preflop": "play4", "flop": "play2", "river": "play1"}

# Hands that trigger the free Bonus Wheel on a win (mirrors the command game).
WHEEL_QUALIFYING_HANDS = frozenset({
    "three_of_a_kind", "straight", "flush", "full_house",
    "four_of_a_kind", "straight_flush", "royal_flush",
})


def _weighted_spin(segments, rng) -> tuple[str, int]:
    """Pick a (label, multiplier) from weighted wheel/spin segments."""
    weights = [w for (_, _, w) in segments]
    idx = rng.choices(range(len(segments)), weights=weights, k=1)[0]
    label, mult, _ = segments[idx]
    return label, int(mult)


def resolve_hand(player, dealer, community, ante, blind, trips, play_bet, folded):
    """Compute the Ante/Blind/Play/Trips result for one player vs the dealer.

    Shared by the solo game and the multiplayer table so both use identical
    rules (UTH: dealer qualifies on a pair+, blind pays the bonus paytable on
    straight+, ante pushes if the dealer doesn't qualify). Returns a result dict.
    """
    p_rank, p_score = evaluate_holdem_hand(player + community)
    d_rank, d_score = evaluate_holdem_hand(dealer + community)
    dealer_qualifies = d_rank != "high_card"

    if trips:
        tmult = XTREME_HOLDEM_TRIPS_PAYTABLE.get(p_rank, 0)
        trips_result = int(trips * tmult) if tmult else -trips
    else:
        trips_result = 0

    if folded:
        ante_result, blind_result, play_result = -ante, -blind, 0
        outcome = "fold"
    elif p_score > d_score:
        play_result = play_bet
        ante_result = ante if dealer_qualifies else 0
        bmult = XTREME_HOLDEM_BLIND_PAYTABLE.get(p_rank, 0)
        blind_result = int(blind * bmult) if bmult else 0
        outcome = "win"
    elif p_score < d_score:
        play_result = -play_bet
        ante_result = -ante if dealer_qualifies else 0
        blind_result = -blind
        outcome = "loss"
    else:
        play_result = ante_result = blind_result = 0
        outcome = "push"

    return {
        "outcome": outcome,
        "net": play_result + ante_result + blind_result + trips_result,
        "play_result": play_result,
        "ante_result": ante_result,
        "blind_result": blind_result,
        "trips_result": trips_result,
        "player_rank": p_rank,
        "dealer_rank": d_rank,
        "dealer_qualifies": dealer_qualifies,
        "play_bet": play_bet,
    }


def resolve_side_bets(player, dealer, community, *, ante, hcb, spades, spin,
                      hcb_mult, folded, outcome, player_rank, rng):
    """Compute the optional side-bet nets + display details for one player.

    Shared by the solo game and the multiplayer table so both match the
    command game exactly:
      - **Hole Card Bonus** / **Spadez** pay odds-style (win → +stake*mult,
        loss → -stake). ``hcb_mult`` is evaluated from the hole cards at deal.
      - **Bonus Spin Xtreme** (opt-in ``spin``) triggers on a pocket pair or a
        qualifying flop; pays total-return ``spin*mult`` (net ``spin*(mult-1)``),
        otherwise the spin stake is lost.
      - **Bonus Wheel** is FREE (no stake): on a non-folded win with a
        three-of-a-kind-or-better hand it awards ``wheel_mult * ante``.

    Returns ``(side_net, details)`` where ``side_net`` adds to the hand net.
    """
    details: dict = {}
    side_net = 0

    if hcb:
        hcb_result = hcb * hcb_mult if hcb_mult > 0 else -hcb
        side_net += hcb_result
        details["hcb"] = {"bet": hcb, "mult": hcb_mult, "result": hcb_result}

    if spades:
        count = sum(1 for c in player + dealer + community if c["suit"] == SPADE)
        sp_mult = XTREME_HOLDEM_SPADES_PAYTABLE.get(count, 0)
        sp_result = spades * sp_mult if sp_mult > 0 else -spades
        side_net += sp_result
        details["spades"] = {"bet": spades, "count": count, "mult": sp_mult, "result": sp_result}

    if spin:
        triggered = (not folded) and (
            hole_cards_are_pair(player) or flop_qualifies_for_spin(community[:3])
        )
        if triggered:
            label, mult = _weighted_spin(XTREME_HOLDEM_SPIN_SEGMENTS, rng)
            spin_result = spin * mult - spin  # total return spin*mult on a spin stake
            details["spin"] = {"bet": spin, "triggered": True, "label": label, "mult": mult, "result": spin_result}
        else:
            spin_result = -spin
            details["spin"] = {"bet": spin, "triggered": False, "label": None, "mult": 0, "result": spin_result}
        side_net += spin_result

    if (not folded) and outcome == "win" and player_rank in WHEEL_QUALIFYING_HANDS:
        label, mult = _weighted_spin(XTREME_HOLDEM_WHEEL_SEGMENTS, rng)
        wheel_bonus = mult * ante
        side_net += wheel_bonus
        details["wheel"] = {"triggered": True, "label": label, "mult": mult, "bonus": wheel_bonus}

    return side_net, details


class XtremeHoldemGame:
    def __init__(self, ante: int, trips: int = 0, hcb: int = 0, spades: int = 0,
                 spin: int = 0, rng: random.Random | None = None):
        self.ante = int(ante)
        self.blind = int(ante)  # ante and blind are equal
        self.trips = int(trips)
        self.hcb = int(hcb)
        self.spades = int(spades)
        self.spin = int(spin)
        self.play_bet = 0
        self.phase = "preflop"
        self.folded = False
        self.resolved = False
        self.result: dict | None = None

        self.rng = rng or random
        deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
        self.rng.shuffle(deck)
        self.player = [deck.pop(), deck.pop()]
        self.dealer = [deck.pop(), deck.pop()]
        self.community = [deck.pop() for _ in range(5)]
        # Hole Card Bonus is fixed by the hole cards, so evaluate it up front.
        self.hcb_mult = evaluate_hole_card_bonus(self.player[0], self.player[1]) if self.hcb else 0

    # ── flow ────────────────────────────────────────────────────────────
    def visible_community(self) -> list[dict]:
        if self.resolved:
            return self.community
        if self.phase == "preflop":
            return []
        if self.phase == "flop":
            return self.community[:3]
        return self.community  # river: all five are revealed for the final decision

    def play_bet_for_phase(self) -> int:
        return PLAY_MULT.get(self.phase, 0) * self.ante

    def decide(self, decision: str) -> dict:
        """Apply a decision. Play decisions resolve the hand immediately."""
        if self.resolved:
            return {"ok": False, "error": "Hand already over."}
        if self.phase == "preflop":
            if decision == "play4":
                self.play_bet = 4 * self.ante
                return self._resolve()
            if decision == "check":
                self.phase = "flop"
                return {"ok": True}
        elif self.phase == "flop":
            if decision == "play2":
                self.play_bet = 2 * self.ante
                return self._resolve()
            if decision == "check":
                self.phase = "river"
                return {"ok": True}
        elif self.phase == "river":
            if decision == "play1":
                self.play_bet = 1 * self.ante
                return self._resolve()
            if decision == "fold":
                self.folded = True
                return self._resolve()
        return {"ok": False, "error": "Invalid decision for this phase."}

    def _resolve(self) -> dict:
        res = resolve_hand(
            self.player, self.dealer, self.community,
            self.ante, self.blind, self.trips, self.play_bet, self.folded,
        )
        side_net, side = resolve_side_bets(
            self.player, self.dealer, self.community,
            ante=self.ante, hcb=self.hcb, spades=self.spades, spin=self.spin,
            hcb_mult=self.hcb_mult, folded=self.folded,
            outcome=res["outcome"], player_rank=res["player_rank"], rng=self.rng,
        )
        self.resolved = True
        self.result = {
            **res,
            "net": res["net"] + side_net,
            "side": side,
            "committed": (self.ante + self.blind + self.trips
                          + self.hcb + self.spades + self.spin + self.play_bet),
        }
        return {"ok": True, "resolved": True}

    # ── serialization ─────────────────────────────────────────────────────
    def state(self) -> dict:
        st = {
            "phase": self.phase,
            "resolved": self.resolved,
            "ante": self.ante,
            "blind": self.blind,
            "trips": self.trips,
            "hcb": self.hcb,
            "spades": self.spades,
            "spin": self.spin,
            "player": self.player,
            "community": self.visible_community(),
            "play_bet_for_phase": self.play_bet_for_phase(),
        }
        if self.resolved:
            st["dealer"] = self.dealer
            st["result"] = self.result
        else:
            st["dealer"] = [{"rank": "?", "suit": "?"}, {"rank": "?", "suit": "?"}]
        return st
