"""Single-player Blackjack engine for the Discord Activity.

Reuses ``utils.casino_logic.cards.calculate_bj_score``. Pure logic (no
networking / balances). Dealer stands on all 17. Blackjack pays 3:2; the cog
settles the round net (``payout - total_wagered``) and audits it.

Parity additions (mirrors ``cogs/casino_views/complex_games.py`` BlackjackView):

* **Split** — available before any other action when the initial two cards have
  equal *rank value* (J/Q/K all count as 10, A as 11). One split max. The second
  bet equals the original bet and is folded into ``total_wagered`` (the cog
  deducts the extra stake before calling ``split()``; the engine only accounts
  it). Play proceeds hand 1 then hand 2. Each hand may hit / stand. **Double
  after split is NOT allowed** (mirrors the command's ``_can_double`` which is
  false once ``self._split`` is set). Per-hand settlement: a winning hand pays
  its own bet as profit, a push refunds that hand's bet, a loss forfeits it.

* **Split aces** — special-cased exactly like the command: each ace hand
  receives exactly one card, then both hands auto-stand and resolve against the
  dealer immediately (no further hits / re-splits). A 21 from a split ace is a
  normal 21, not a 3:2 natural (the command compares scores).

* **Insurance** — offered only when the dealer's upcard is an Ace, before any
  action, and not already insured. Costs ``bet // 2`` (added to
  ``total_wagered``). Taking insurance does NOT end the hand. It resolves with
  the round: a dealer natural blackjack pays 2:1 on the insurance bet
  (``insurance_bet * BLACKJACK_INSURANCE_PAYOUT``), otherwise the insurance bet
  is lost. The net insurance component therefore is ``+insurance_bet`` on a win
  (paid 2x, staked 1x) and ``-insurance_bet`` on a loss — mirroring the
  command's ``insurance_delta = insurance_payout - insurance_bet``.

Natural / dealer-peek flow: as before, a player natural (21 on the first two
cards) auto-resolves at deal time, **except** when the dealer's upcard is an Ace
— in that case we leave the hand open so the cog can offer insurance before the
showdown. ``state()`` exposes ``can_insure`` for that decision; calling
``stand()`` (the player declining further action) then runs the dealer and
settles the natural correctly. This matches the command, where the insurance
decision happens before the dealer's hole card is revealed.

Backward compatibility: the single-hand ``player`` / ``player_score`` /
``can_double`` fields and the ``result`` shape (``outcome``, ``net``,
``player_score``, ``dealer_score``, ``total_wagered``) are all preserved. New
fields (``hands``, ``active_hand``, ``can_split``, ``can_insure``, ``insured``)
and a ``result`` breakdown (``hands``, ``insurance``) are *added*, never
renamed, so ``_settle_simple(..., result["net"], total_wagered,
profit_only=True)`` and the existing client keep working unchanged.
"""

from __future__ import annotations

import random

from utils.casino_logic.cards import calculate_bj_score
from utils.ServerLeaderboard import BLACKJACK_INSURANCE_PAYOUT

RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["♠", "♥", "♦", "♣"]


def _rank_value(rank: str) -> int:
    """Blackjack rank value used for split eligibility (mirrors the command)."""
    if rank in ("J", "Q", "K"):
        return 10
    if rank == "A":
        return 11
    return int(rank)


class BlackjackGame:
    def __init__(self, bet: int, rng: random.Random | None = None):
        self.bet = int(bet)
        self.total_wagered = self.bet
        self.doubled = False
        self.phase = "player"  # player | done
        self.resolved = False
        self.result: dict | None = None

        # Split state
        self.is_split = False
        self.split_hand: list[dict] = []
        self.split_bet = 0
        self.active_hand = 0  # index of the hand currently being played (0 or 1)
        self._hand1_done = False  # hand 1 finished (stood / busted / 21)

        # Insurance state
        self.insured = False
        self.insurance_bet = 0

        r = rng or random
        self.deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
        r.shuffle(self.deck)
        self.player = [self.deck.pop(), self.deck.pop()]
        self.dealer = [self.deck.pop(), self.deck.pop()]

        # A player natural auto-resolves at deal time, EXCEPT when the dealer
        # shows an Ace: leave the hand open so the cog can offer insurance
        # before the showdown (dealer-peek parity with the command).
        if calculate_bj_score(self.player) == 21 and not self._dealer_shows_ace():
            self._resolve(natural=True)

    # ── helpers ──────────────────────────────────────────────────────────
    def _draw(self) -> dict:
        return self.deck.pop()

    def _dealer_shows_ace(self) -> bool:
        return self.dealer[0]["rank"] == "A"

    def _active(self) -> list[dict]:
        """The hand currently being played."""
        if self.is_split and self.active_hand == 1:
            return self.split_hand
        return self.player

    def can_split(self) -> bool:
        # Mirror the command's _can_split: an unsplit initial 2-card hand whose
        # two cards share a rank value. The command does NOT block on insurance
        # (insuring keeps the hand at 2 cards), so neither do we; hitting (len !=
        # 2), doubling (len 3) and a prior split are all implicitly excluded.
        if self.phase != "player" or self.resolved or self.is_split or len(self.player) != 2:
            return False
        return _rank_value(self.player[0]["rank"]) == _rank_value(self.player[1]["rank"])

    def can_insure(self) -> bool:
        if self.phase != "player" or self.resolved:
            return False
        return self._dealer_shows_ace() and not self.insured and not self.is_split and not self.doubled and len(self.player) == 2

    def can_double(self) -> bool:
        # Double after split is not allowed (mirrors the command). Otherwise
        # only on the first two cards of an unsplit hand.
        if self.phase != "player" or self.resolved or self.is_split:
            return False
        return len(self.player) == 2

    # ── actions ──────────────────────────────────────────────────────────
    def insure(self) -> dict:
        if not self.can_insure():
            return {"ok": False, "error": "Insurance not available."}
        self.insurance_bet = self.bet // 2
        self.insured = True
        self.total_wagered += self.insurance_bet
        return {"ok": True}

    def split(self) -> dict:  # type: ignore[override]
        if not self.can_split():
            return {"ok": False, "error": "Cannot split now."}
        self.is_split = True
        self.split_bet = self.bet
        self.total_wagered += self.split_bet
        self.active_hand = 0
        # Move the second card to the split hand, deal one new card to each.
        self.split_hand = [self.player.pop()]
        self.player.append(self._draw())
        self.split_hand.append(self._draw())

        # Split aces: exactly one card each, both auto-stand and resolve now.
        if self.player[0]["rank"] == "A" and self.split_hand[0]["rank"] == "A":
            self._hand1_done = True
            self.active_hand = 1
            self._dealer_play_and_resolve()
        return {"ok": True}

    def hit(self) -> dict:
        if self.resolved or self.phase != "player":
            return {"ok": False, "error": "Cannot hit now."}
        hand = self._active()
        hand.append(self._draw())
        score = calculate_bj_score(hand)
        if score >= 21:
            # Bust or 21 ends this hand (auto-stand on the active hand).
            self._advance_or_resolve()
        return {"ok": True}

    def double(self) -> dict:
        if not self.can_double():
            return {"ok": False, "error": "Can only double on your first two cards."}
        self.doubled = True
        self.total_wagered = self.bet * 2
        self.player.append(self._draw())
        self._advance_or_resolve()
        return {"ok": True}

    def stand(self) -> dict:
        if self.resolved or self.phase != "player":
            return {"ok": False, "error": "Cannot stand now."}
        self._advance_or_resolve()
        return {"ok": True}

    def _advance_or_resolve(self) -> None:
        """End the active hand: move to hand 2 if splitting, else go to dealer."""
        if self.is_split and not self._hand1_done:
            self._hand1_done = True
            self.active_hand = 1
            return
        self._dealer_play_and_resolve()

    def _dealer_play_and_resolve(self) -> None:
        while calculate_bj_score(self.dealer) < 17:
            self.dealer.append(self._draw())
        self._resolve()

    # ── resolution ───────────────────────────────────────────────────────
    def _compare(self, hand: list[dict], bet: int, ds: int) -> dict:
        """Compare one hand to the dealer. Returns a per-hand breakdown dict.

        ``net`` is this hand's contribution to the round net (profit on win,
        0 on push, -bet on loss). ``return_`` is what gets credited back for
        this hand (stake+profit on win, stake on push, 0 on loss).
        """
        score = calculate_bj_score(hand)
        if score > 21:
            outcome, net, ret = "loss", -bet, 0
        elif ds > 21 or score > ds:
            outcome, net, ret = "win", bet, bet * 2
        elif score < ds:
            outcome, net, ret = "loss", -bet, 0
        else:
            outcome, net, ret = "push", 0, bet
        return {"outcome": outcome, "net": net, "return": ret, "bet": bet, "score": score}

    def _settle_insurance(self, ds: int) -> dict:
        """Mirror the command's _settle_insurance math.

        Dealer natural blackjack (2 cards, 21) pays ``insurance_bet *
        BLACKJACK_INSURANCE_PAYOUT`` (the credited amount); the net component is
        that payout minus the staked insurance bet. Otherwise the bet is lost.
        """
        if self.insurance_bet <= 0:
            return {"taken": False, "net": 0, "payout": 0}
        dealer_natural = ds == 21 and len(self.dealer) == 2
        if dealer_natural:
            payout = self.insurance_bet * BLACKJACK_INSURANCE_PAYOUT
            return {"taken": True, "outcome": "win", "net": payout - self.insurance_bet,
                    "payout": payout, "bet": self.insurance_bet}
        return {"taken": True, "outcome": "loss", "net": -self.insurance_bet,
                "payout": 0, "bet": self.insurance_bet}

    def _resolve(self, natural: bool = False) -> None:
        ds = calculate_bj_score(self.dealer)
        dealer_natural = ds == 21 and len(self.dealer) == 2

        ins = self._settle_insurance(ds)

        if self.is_split:
            h1 = self._compare(self.player, self.bet, ds)
            h2 = self._compare(self.split_hand, self.split_bet, ds)
            hands = [h1, h2]
            net = h1["net"] + h2["net"] + ins["net"]
            wins = sum(1 for h in hands if h["outcome"] == "win")
            losses = sum(1 for h in hands if h["outcome"] == "loss")
            outcome = "win" if wins > losses else ("loss" if losses > wins else "push")
            ps = calculate_bj_score(self.player)
        elif natural:
            if dealer_natural:
                hand = {"outcome": "push", "net": 0, "return": self.bet,
                        "bet": self.bet, "score": calculate_bj_score(self.player)}
            else:
                profit = round(1.5 * self.bet)
                hand = {"outcome": "blackjack", "net": profit, "return": self.bet + profit,
                        "bet": self.bet, "score": calculate_bj_score(self.player)}
            hands = [hand]
            net = hand["net"] + ins["net"]
            outcome = hand["outcome"]
            ps = hand["score"]
        else:
            # Single hand (possibly doubled). Use the doubled bet for accounting.
            bet = self.bet * 2 if self.doubled else self.bet
            hand = self._compare(self.player, bet, ds)
            hands = [hand]
            net = hand["net"] + ins["net"]
            outcome = hand["outcome"]
            ps = hand["score"]

        self.phase = "done"
        self.resolved = True
        self.result = {
            "outcome": outcome,
            "net": net,
            "player_score": ps,
            "dealer_score": ds,
            "total_wagered": self.total_wagered,
            "hands": hands,
            "insurance": ins,
        }

    # ── view ─────────────────────────────────────────────────────────────
    def _hands_list(self) -> list[dict]:
        """Hands as a list (1 element when unsplit) for the client."""
        out = [{
            "cards": self.player,
            "score": calculate_bj_score(self.player),
            "bet": self.bet,
        }]
        if self.is_split:
            out.append({
                "cards": self.split_hand,
                "score": calculate_bj_score(self.split_hand),
                "bet": self.split_bet,
            })
        return out

    def state(self) -> dict:
        st = {
            "bet": self.bet,
            "doubled": self.doubled,
            "phase": self.phase,
            "resolved": self.resolved,
            # Backward-compatible single-hand fields.
            "player": self.player,
            "player_score": calculate_bj_score(self.player),
            "can_double": self.can_double(),
            # New parity fields.
            "split": self.is_split,
            "hands": self._hands_list(),
            "active_hand": self.active_hand,
            "can_split": self.can_split(),
            "can_insure": self.can_insure(),
            "insured": self.insured,
            "insurance_bet": self.insurance_bet,
            "total_wagered": self.total_wagered,
        }
        if self.resolved:
            st["dealer"] = self.dealer
            st["dealer_score"] = calculate_bj_score(self.dealer)
            st["result"] = self.result
        else:
            # Hide the dealer's hole card during the player's turn.
            st["dealer"] = [self.dealer[0], {"rank": "?", "suit": "?"}]
            st["dealer_score"] = None
        return st
