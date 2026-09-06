"""Single-player Video Poker engine for the Discord Activity.

Feature parity with the ``!vp`` command: three variants (Jacks or Better,
Deuces Wild, Bonus Poker) and a Double-or-Nothing bonus round after a win.
Reuses the bot's evaluators + paytables. Pure logic (no networking / no
balances): the cog applies buffs, credits, and audits the deltas this engine
reports. Payout follows the "for 1" model — credited payout = bet * multiplier,
so the base round net is ``payout - bet`` (a pair of jacks pushes).
"""

from __future__ import annotations

import random

from utils.casino_logic.poker_hands import (
    evaluate_video_poker_hand,
    evaluate_deuces_wild_hand,
    evaluate_bonus_poker_hand,
)
from utils.ServerLeaderboard import (
    VIDEOPOKER_PAYTABLE, VIDEOPOKER_HAND_DISPLAY,
    VIDEOPOKER_DEUCES_WILD_PAYTABLE, VIDEOPOKER_DEUCES_WILD_DISPLAY,
    VIDEOPOKER_BONUS_PAYTABLE, VIDEOPOKER_BONUS_DISPLAY,
    VIDEOPOKER_MAX_DOUBLES,
)

RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["♠", "♥", "♦", "♣"]
_RANK_VALUE = {r: i for i, r in enumerate(RANKS, start=2)}  # 2..14 (A high)

# variant key -> (evaluator, paytable, display map)
VARIANTS = {
    "jacks":  (evaluate_video_poker_hand, VIDEOPOKER_PAYTABLE, VIDEOPOKER_HAND_DISPLAY),
    "deuces": (evaluate_deuces_wild_hand, VIDEOPOKER_DEUCES_WILD_PAYTABLE, VIDEOPOKER_DEUCES_WILD_DISPLAY),
    "bonus":  (evaluate_bonus_poker_hand, VIDEOPOKER_BONUS_PAYTABLE, VIDEOPOKER_BONUS_DISPLAY),
}
DEFAULT_VARIANT = "jacks"


def _fresh_deck(rng: random.Random) -> list[dict]:
    deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
    rng.shuffle(deck)
    return deck


class VideoPokerGame:
    def __init__(self, bet: int, variant: str = DEFAULT_VARIANT, rng: random.Random | None = None):
        self.bet = int(bet)
        self.variant = variant if variant in VARIANTS else DEFAULT_VARIANT
        self.drawn = False
        self.result: dict | None = None
        self._rng = rng or random
        self.deck = _fresh_deck(self._rng)
        self.hand = [self.deck.pop() for _ in range(5)]

        # ── Double-or-Nothing state ──
        # phase: "deal" -> "done" (no win) | "double_offer" -> "double_pick" -> ...
        self.phase = "deal"
        self.payout = 0              # winnings currently at risk (buffed, set by cog)
        self.double_count = 0
        self.double_cards: list[dict] = []  # [dealer, c1, c2, c3, c4] while picking

    # ── draw ────────────────────────────────────────────────────────────
    def draw(self, holds: list[bool]) -> dict:
        if self.drawn:
            return {"ok": False, "error": "Already drawn."}
        holds = [bool(h) for h in (holds or [])]
        holds += [False] * (5 - len(holds))
        for i in range(5):
            if not holds[i]:
                self.hand[i] = self.deck.pop()

        evaluator, paytable, display = VARIANTS[self.variant]
        rank = evaluator(self.hand)
        mult = paytable.get(rank, 0)
        payout = self.bet * mult
        net = payout - self.bet
        self.drawn = True
        self.payout = payout
        self.result = {
            "rank": rank,
            "rank_display": display.get(rank, rank),
            "multiplier": mult,
            "payout": payout,
            "net": net,
            "variant": self.variant,
        }
        # Double-or-Nothing is offered only on a profitable win.
        self.phase = "double_offer" if (net > 0 and VIDEOPOKER_MAX_DOUBLES > 0) else "done"
        return {"ok": True}

    def can_double(self) -> bool:
        return self.phase == "double_offer"

    # ── double-or-nothing ───────────────────────────────────────────────
    def start_double(self) -> dict:
        if self.phase != "double_offer":
            return {"ok": False, "error": "No double available."}
        deck = _fresh_deck(self._rng)
        self.double_cards = [deck.pop() for _ in range(5)]  # index 0 = dealer
        self.phase = "double_pick"
        return {"ok": True}

    def double_pick(self, index) -> dict:
        if self.phase != "double_pick":
            return {"ok": False, "error": "No pick in progress."}
        try:
            index = int(index)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Pick a card 1-4."}
        if not (1 <= index <= 4):
            return {"ok": False, "error": "Pick a card 1-4."}

        dealer = self.double_cards[0]
        player = self.double_cards[index]
        dv = _RANK_VALUE[dealer["rank"]]
        pv = _RANK_VALUE[player["rank"]]
        self.double_count += 1

        if pv > dv:
            outcome, delta = "win", self.payout      # gain another `payout`
            self.payout *= 2
        elif pv < dv:
            outcome, delta = "loss", -self.payout     # forfeit all current winnings
            self.payout = 0
        else:
            outcome, delta = "tie", 0                 # push — keep current winnings

        # Another round? (never after a loss; tie/win continue up to the cap)
        if outcome != "loss" and self.double_count < VIDEOPOKER_MAX_DOUBLES:
            self.phase = "double_offer"
            continues = True
        else:
            self.phase = "done"
            continues = False
            self.double_cards = []

        return {
            "ok": True, "outcome": outcome, "delta": delta,
            "dealer": dealer, "player": player, "picked_index": index,
            "payout": self.payout, "continues": continues,
        }

    def collect(self) -> dict:
        # Only collectable while the double is merely OFFERED. Once start_double
        # has dealt and revealed the dealer card (phase "double_pick"), the
        # player is committed to picking — they can't collect to dodge an
        # unfavourable dealer card.
        if self.phase != "double_offer":
            return {"ok": False, "error": "Nothing to collect."}
        self.phase = "done"
        self.double_cards = []
        return {"ok": True}

    # ── serialization ───────────────────────────────────────────────────
    def state(self) -> dict:
        st = {
            "bet": self.bet,
            "variant": self.variant,
            "drawn": self.drawn,
            "hand": self.hand,
            "result": self.result,
            "phase": self.phase,
            "payout": self.payout,
            "double_count": self.double_count,
            "max_doubles": VIDEOPOKER_MAX_DOUBLES,
        }
        # While picking, reveal ONLY the dealer card; the player's options stay
        # hidden until they choose.
        if self.phase == "double_pick" and self.double_cards:
            st["double"] = {"dealer": self.double_cards[0], "picks": 4}
        return st
