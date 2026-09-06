"""Single-hand Gin Rummy engine (2-player, plus a house AI) for the Discord Activity.

Pure game logic — no networking, no balances. The cog (cogs/activity_api.py)
handles WebSocket transport and any money/scoring persistence. Mirrors the
conventions in ``utils/xtreme_table.py``:

  * Cards are ``{"rank": "A".."K"/"10", "suit": "♠♥♦♣"}`` dicts (see
    ``utils/xtreme_holdem_game.py`` RANKS/SUITS).
  * ``state_for(pid)`` hides the opponent's hand and the stock.
  * Invalid actions return ``{"ok": False, "error": ...}``.

The heart of the engine is :func:`best_arrangement`, the meld-arrangement
optimizer: given a hand it finds the partition into non-overlapping melds
(sets of 3-4 same rank, runs of 3+ consecutive same suit) that minimizes the
deadwood (sum of unmelded card values, Aces low).
"""

from __future__ import annotations

import random
from itertools import combinations

# Aces low: A=1 .. K=13 for run ordering; value capped at 10 for face cards.
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
SUITS = ["♠", "♥", "♦", "♣"]

_RANK_ORDER = {rk: i + 1 for i, rk in enumerate(RANKS)}  # A=1 .. K=13
_RANK_VALUE = {rk: min(_RANK_ORDER[rk], 10) for rk in RANKS}  # A=1, face=10

KNOCK_THRESHOLD = 10
GIN_BONUS = 25
UNDERCUT_BONUS = 25


def card_value(card: dict) -> int:
    """Deadwood value of a card (A=1, 2-10 face value, J/Q/K=10)."""
    return _RANK_VALUE[card["rank"]]


def _card_key(card: dict) -> tuple:
    return (card["rank"], card["suit"])


# ── meld enumeration ────────────────────────────────────────────────────────
def _all_melds(cards: list[dict]) -> list[list[dict]]:
    """Every valid meld (set or run) that can be formed from ``cards``.

    Sets: 3 or 4 cards of the same rank. Runs: 3+ consecutive same-suit cards.
    Returned melds are lists of the actual card dicts from ``cards``.
    """
    melds: list[list[dict]] = []

    # Sets: group by rank, take all combinations of size 3 and 4.
    by_rank: dict[str, list[dict]] = {}
    for c in cards:
        by_rank.setdefault(c["rank"], []).append(c)
    for group in by_rank.values():
        if len(group) >= 3:
            for size in (3, 4):
                for combo in combinations(group, size):
                    melds.append(list(combo))

    # Runs: group by suit, sort by rank order, find maximal consecutive spans,
    # then enumerate every sub-run of length >= 3 within each span.
    by_suit: dict[str, list[dict]] = {}
    for c in cards:
        by_suit.setdefault(c["suit"], []).append(c)
    for group in by_suit.values():
        # Dedupe by rank (a suit can't legitimately repeat a rank in one deck,
        # but be defensive) and sort by ascending rank order.
        seen: dict[int, dict] = {}
        for c in group:
            seen.setdefault(_RANK_ORDER[c["rank"]], c)
        ordered = [seen[k] for k in sorted(seen)]
        n = len(ordered)
        for i in range(n):
            run = [ordered[i]]
            for j in range(i + 1, n):
                prev = _RANK_ORDER[ordered[j - 1]["rank"]]
                cur = _RANK_ORDER[ordered[j]["rank"]]
                if cur == prev + 1:
                    run.append(ordered[j])
                    if len(run) >= 3:
                        melds.append(list(run))
                else:
                    break
    return melds


def best_arrangement(cards: list[dict]):
    """Find the meld partition that minimizes deadwood.

    Returns ``(melds, deadwood_cards, deadwood_value)`` where:
      * ``melds`` is a list of melds (each a list of card dicts),
      * ``deadwood_cards`` is the list of unmelded card dicts,
      * ``deadwood_value`` is the summed value of the deadwood (Aces low).

    Cards can't appear in two melds. Brute force over compatible meld subsets is
    fine for 10-11 card hands. The search is recursive with greedy pruning: at
    each step it picks one uncovered card and either melds it (trying each meld
    that covers it) or discards it as deadwood, keeping the minimum.
    """
    if not cards:
        return [], [], 0

    candidate_melds = _all_melds(cards)

    # Index each card by identity so meld membership uses positions, avoiding
    # confusion between equal-looking dicts.
    n = len(cards)
    # Map each meld to a frozenset of the indices it covers.
    meld_indices: list[tuple[frozenset, list[dict]]] = []
    for meld in candidate_melds:
        idxs = frozenset(_index_of(cards, c) for c in meld)
        meld_indices.append((idxs, meld))

    # For each card index, the melds that cover it.
    melds_for: list[list[int]] = [[] for _ in range(n)]
    for mi, (idxs, _meld) in enumerate(meld_indices):
        for ci in idxs:
            melds_for[ci].append(mi)

    best = {"deadwood": None, "melds": None, "covered": None}

    def recurse(start: int, used: frozenset, chosen: list[int], dead_val: int):
        # Prune: if current deadwood already worse than best, bail.
        if best["deadwood"] is not None and dead_val >= best["deadwood"]:
            return
        # Find next uncovered card from ``start``.
        ci = start
        while ci < n and ci in used:
            ci += 1
        if ci == n:
            if best["deadwood"] is None or dead_val < best["deadwood"]:
                best["deadwood"] = dead_val
                best["melds"] = list(chosen)
                best["covered"] = used
            return
        # Option A: leave this card as deadwood.
        recurse(ci + 1, used, chosen, dead_val + card_value(cards[ci]))
        # Option B: cover this card with a meld it belongs to (that doesn't
        # collide with already-used cards).
        for mi in melds_for[ci]:
            idxs = meld_indices[mi][0]
            if idxs & used:
                continue
            recurse(ci + 1, used | idxs, chosen + [mi], dead_val)

    recurse(0, frozenset(), [], 0)

    chosen_melds = [meld_indices[mi][1] for mi in (best["melds"] or [])]
    covered = best["covered"] or frozenset()
    deadwood_cards = [cards[i] for i in range(n) if i not in covered]
    return chosen_melds, deadwood_cards, best["deadwood"] or 0


def _index_of(cards: list[dict], card: dict) -> int:
    """Identity-based index lookup (matches the exact dict object)."""
    for i, c in enumerate(cards):
        if c is card:
            return i
    # Fallback to value-equality if identity fails.
    for i, c in enumerate(cards):
        if _card_key(c) == _card_key(card):
            return i
    raise ValueError("card not in hand")


def deadwood_value(cards: list[dict]) -> int:
    """Convenience: minimum deadwood value of a hand under best arrangement."""
    return best_arrangement(cards)[2]


# ── layoff ───────────────────────────────────────────────────────────────────
def compute_layoffs(defender_deadwood: list[dict], knocker_melds: list[list[dict]]):
    """Lay off as many defender deadwood cards as possible onto knocker melds.

    Returns ``(remaining_deadwood_cards, laid_off_cards)``. Simplest correct
    approach: greedily extend each knocker meld with any defender deadwood card
    that legally fits (matching rank for a set, adjacent same-suit rank for a
    run), iterating until no more can be placed.
    """
    melds = [list(m) for m in knocker_melds]
    remaining = list(defender_deadwood)
    laid_off: list[dict] = []

    progress = True
    while progress:
        progress = False
        for meld in melds:
            for card in list(remaining):
                if _fits_meld(card, meld):
                    meld.append(card)
                    remaining.remove(card)
                    laid_off.append(card)
                    progress = True
    return remaining, laid_off


def _is_set(meld: list[dict]) -> bool:
    return len(meld) >= 2 and len({c["rank"] for c in meld}) == 1


def _is_run(meld: list[dict]) -> bool:
    if len(meld) < 2:
        return False
    if len({c["suit"] for c in meld}) != 1:
        return False
    orders = sorted(_RANK_ORDER[c["rank"]] for c in meld)
    return all(orders[i] + 1 == orders[i + 1] for i in range(len(orders) - 1))


def _fits_meld(card: dict, meld: list[dict]) -> bool:
    """Whether ``card`` can legally extend ``meld`` (a set or run)."""
    if _is_set(meld):
        # A set can hold at most 4 cards, all same rank, distinct suits.
        if len(meld) >= 4:
            return False
        return (card["rank"] == meld[0]["rank"]
                and card["suit"] not in {c["suit"] for c in meld})
    if _is_run(meld):
        if card["suit"] != meld[0]["suit"]:
            return False
        orders = {_RANK_ORDER[c["rank"]] for c in meld}
        lo, hi = min(orders), max(orders)
        co = _RANK_ORDER[card["rank"]]
        return co == lo - 1 or co == hi + 1
    return False


# ── game ─────────────────────────────────────────────────────────────────────
class GinRummyGame:
    """A single hand of 2-player Gin Rummy.

    Seats are added with :meth:`seat`; the first seated player is the dealer,
    the second the non-dealer. :meth:`start_hand` deals 10 each, flips one
    upcard, and enters the ``first_upcard`` phase where the non-dealer (then,
    on a pass, the dealer) may take the upcard.
    """

    def __init__(self, rng: random.Random | None = None):
        self._rng = rng or random
        self.players: list[dict] = []  # [{pid, name, uid, hand}]
        self.deck: list[dict] = []  # stock
        self.discard: list[dict] = []  # discard pile, top == [-1]
        self.phase = "waiting"  # waiting|first_upcard|draw|discard|gameover
        self.turn: str | None = None  # pid whose action it is
        self.dealer_pid: str | None = None
        self._first_upcard_pass = 0  # how many players have passed the upcard
        self.result_data: dict | None = None
        self.scores: dict[str, dict] | None = None  # breakdown at end

    # ── seating ────────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int) -> dict:
        self.players.append({"pid": pid, "name": name, "uid": int(uid), "hand": []})
        return self.players[-1]

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def _opponent(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] != pid), None)

    # ── dealing ────────────────────────────────────────────────────────────
    def start_hand(self, hands: dict | None = None, upcard: dict | None = None,
                   stock: list[dict] | None = None) -> dict:
        """Deal a new hand.

        For deterministic tests, inject ``hands`` ({pid: [10 cards]}),
        ``upcard`` (one card), and/or ``stock`` (remaining cards). Anything not
        injected is dealt from a freshly shuffled deck.
        """
        if len(self.players) != 2:
            return {"ok": False, "error": "Need exactly two seated players."}

        # Dealer is the first seated player; non-dealer acts first.
        self.dealer_pid = self.players[0]["pid"]

        deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
        if hands or upcard or stock is not None:
            # Remove any injected cards from the master deck so the auto-dealt
            # remainder stays consistent.
            taken: list[tuple] = []
            if hands:
                for cs in hands.values():
                    taken += [_card_key(c) for c in cs]
            if upcard:
                taken.append(_card_key(upcard))
            if stock is not None:
                taken += [_card_key(c) for c in stock]
            taken_set = set(taken)
            deck = [c for c in deck if _card_key(c) not in taken_set]
            self._rng.shuffle(deck)

            for p in self.players:
                if hands and p["pid"] in hands:
                    p["hand"] = [dict(c) for c in hands[p["pid"]]]
                else:
                    p["hand"] = [deck.pop() for _ in range(10)]
            self.discard = [dict(upcard)] if upcard else [deck.pop()]
            self.deck = [dict(c) for c in stock] if stock is not None else deck
        else:
            self._rng.shuffle(deck)
            for p in self.players:
                p["hand"] = [deck.pop() for _ in range(10)]
            self.discard = [deck.pop()]
            self.deck = deck

        self.phase = "first_upcard"
        self._first_upcard_pass = 0
        # Non-dealer (second seat) decides on the upcard first.
        self.turn = self.players[1]["pid"]
        self.result_data = None
        self.scores = None
        return {"ok": True}

    # ── first upcard decision ───────────────────────────────────────────────
    def take_upcard(self, pid: str) -> dict:
        """During ``first_upcard``, the active player takes the upcard.

        They then must discard (phase -> ``discard``)."""
        if self.phase != "first_upcard":
            return {"ok": False, "error": "Not the upcard phase."}
        if pid != self.turn:
            return {"ok": False, "error": "Not your turn."}
        seat = self.get(pid)
        card = self.discard.pop()
        seat["hand"].append(card)
        self.phase = "discard"
        # turn stays with this player to discard
        return {"ok": True}

    def pass_upcard(self, pid: str) -> dict:
        """During ``first_upcard``, the active player declines the upcard.

        If the non-dealer passes, the dealer gets the option. If both pass, the
        non-dealer draws from stock and play proceeds normally.
        """
        if self.phase != "first_upcard":
            return {"ok": False, "error": "Not the upcard phase."}
        if pid != self.turn:
            return {"ok": False, "error": "Not your turn."}
        self._first_upcard_pass += 1
        if self._first_upcard_pass == 1:
            # Non-dealer passed; offer to the dealer.
            self.turn = self.dealer_pid
            return {"ok": True}
        # Both passed: non-dealer draws from stock to begin normal play.
        self.phase = "draw"
        self.turn = self.players[1]["pid"]
        return {"ok": True}

    # ── normal turn: draw then discard ──────────────────────────────────────
    def draw(self, pid: str, source: str) -> dict:
        """Draw a card from ``"stock"`` or ``"discard"`` (pile top)."""
        if self.phase != "draw":
            return {"ok": False, "error": "Not the draw phase."}
        if pid != self.turn:
            return {"ok": False, "error": "Not your turn."}
        seat = self.get(pid)
        if source == "stock":
            if not self.deck:
                return {"ok": False, "error": "Stock is empty."}
            card = self.deck.pop()
        elif source == "discard":
            if not self.discard:
                return {"ok": False, "error": "Discard pile is empty."}
            card = self.discard.pop()
        else:
            return {"ok": False, "error": "Source must be 'stock' or 'discard'."}
        seat["hand"].append(card)
        self.phase = "discard"
        return {"ok": True, "card": card}

    def discard_card(self, pid: str, index: int, knock: bool = False) -> dict:
        """Discard the card at ``index`` in the player's hand.

        ``knock=True`` ends the hand: it requires that after the discard the
        player's best-arrangement deadwood is <= 10. A 0-deadwood knock is gin.
        """
        if self.phase != "discard":
            return {"ok": False, "error": "Not the discard phase."}
        if pid != self.turn:
            return {"ok": False, "error": "Not your turn."}
        seat = self.get(pid)
        if not isinstance(index, int) or index < 0 or index >= len(seat["hand"]):
            return {"ok": False, "error": "Invalid card index."}

        if knock:
            remaining = seat["hand"][:index] + seat["hand"][index + 1:]
            _melds, _dead_cards, dead_val = best_arrangement(remaining)
            if dead_val > KNOCK_THRESHOLD:
                return {"ok": False,
                        "error": f"Cannot knock: deadwood {dead_val} exceeds {KNOCK_THRESHOLD}."}
            card = seat["hand"].pop(index)
            self.discard.append(card)
            self._finish_knock(pid)
            return {"ok": True, "knocked": True}

        # Normal discard.
        card = seat["hand"].pop(index)
        self.discard.append(card)

        # Dead-hand check: if the stock is down to 2 cards and nobody knocked,
        # the hand is a draw/push.
        if len(self.deck) <= 2:
            self._finish_draw()
            return {"ok": True, "dead_hand": True}

        # Pass the turn to the opponent.
        opp = self._opponent(pid)
        self.turn = opp["pid"]
        self.phase = "draw"
        return {"ok": True}

    # Convenience alias matching the spec name.
    def discard(self, pid: str, index: int, knock: bool = False) -> dict:
        return self.discard_card(pid, index, knock=knock)

    # ── end-of-hand resolution ──────────────────────────────────────────────
    def _finish_knock(self, knocker_pid: str) -> None:
        knocker = self.get(knocker_pid)
        defender = self._opponent(knocker_pid)

        k_melds, _k_dead_cards, k_dead = best_arrangement(knocker["hand"])
        d_melds, d_dead_cards, d_dead_before = best_arrangement(defender["hand"])

        gin = (k_dead == 0)

        if gin:
            # No layoffs allowed on gin.
            laid_off: list[dict] = []
            d_dead = d_dead_before
        else:
            remaining, laid_off = compute_layoffs(d_dead_cards, k_melds)
            d_dead = sum(card_value(c) for c in remaining)

        breakdown: dict[str, dict] = {}
        winner_uid = None
        undercut = False
        points = 0

        if gin:
            points = (d_dead - k_dead) + GIN_BONUS  # k_dead == 0
            winner_uid = knocker["uid"]
            kind = "gin"
        elif d_dead <= k_dead:
            # Undercut: defender wins the difference + bonus.
            undercut = True
            points = (k_dead - d_dead) + UNDERCUT_BONUS
            winner_uid = defender["uid"]
            kind = "undercut"
        else:
            points = d_dead - k_dead
            winner_uid = knocker["uid"]
            kind = "knock"

        self.phase = "gameover"
        self.turn = None
        self.scores = {
            knocker_pid: {
                "role": "knocker", "deadwood": k_dead, "melds": k_melds,
            },
            defender["pid"]: {
                "role": "defender", "deadwood": d_dead,
                "deadwood_before_layoff": d_dead_before, "melds": d_melds,
                "laid_off": laid_off,
            },
        }
        self.result_data = {
            "winner_uid": winner_uid,
            "points": points,
            "gin": gin,
            "undercut": undercut,
            "kind": kind,
            "knocker_pid": knocker_pid,
            "knocker_deadwood": k_dead,
            "defender_deadwood": d_dead,
            "defender_deadwood_before_layoff": d_dead_before,
            "laid_off": laid_off,
        }

    def _finish_draw(self) -> None:
        """Stock exhausted with no knock -> dead hand / push."""
        self.phase = "gameover"
        self.turn = None
        s = {}
        for p in self.players:
            _melds, _dead_cards, dead = best_arrangement(p["hand"])
            s[p["pid"]] = {"role": "draw", "deadwood": dead, "melds": _melds}
        self.scores = s
        self.result_data = {
            "winner_uid": None,
            "points": 0,
            "gin": False,
            "undercut": False,
            "kind": "draw",
        }

    def result(self) -> dict | None:
        """The final result, or ``None`` if the hand is still in progress."""
        if self.result_data is None:
            return None
        return {
            "winner_uid": self.result_data["winner_uid"],
            "points": self.result_data["points"],
            "gin": self.result_data["gin"],
            "undercut": self.result_data["undercut"],
        }

    # ── serialization ────────────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        """Per-player view: hides the opponent's hand and the stock contents."""
        seat = self.get(pid)
        opp = self._opponent(pid)
        st: dict = {
            "phase": self.phase,
            "turn": self.turn,
            "you": pid,
            "discard_top": self.discard[-1] if self.discard else None,
            "stock_count": len(self.deck),
            "dealer": self.dealer_pid,
            "opponent": {
                "pid": opp["pid"], "name": opp["name"],
                "hand_count": len(opp["hand"]),
            } if opp else None,
        }
        if seat:
            melds, dead_cards, dead_val = best_arrangement(seat["hand"])
            st["your_hand"] = seat["hand"]
            st["your_melds"] = melds
            st["your_deadwood"] = dead_cards
            st["your_deadwood_value"] = dead_val
            st["can_knock"] = (self.phase == "discard" and self.turn == pid)
        if self.phase == "gameover":
            st["scores"] = self.scores
            st["result"] = self.result()
            st["result_detail"] = self.result_data
            # Reveal both hands at the end.
            st["hands"] = {p["pid"]: p["hand"] for p in self.players}
        return st


# ── house AI policy ──────────────────────────────────────────────────────────
def ai_choose_draw(game: GinRummyGame, pid: str) -> str:
    """Choose a draw source for the AI: take the discard top only if it lowers
    deadwood vs the best post-discard hand we'd have after drawing it; else
    draw from stock."""
    seat = game.get(pid)
    if not seat or not game.discard:
        return "stock"
    top = game.discard[-1]
    # Would taking the discard improve our best achievable deadwood?
    cur = best_arrangement(seat["hand"])[2]
    trial = seat["hand"] + [dict(top)]
    # Best deadwood after we'd discard our worst card from the 11-card hand.
    best_after = _min_deadwood_after_discard(trial)
    if best_after < cur:
        return "discard"
    return "stock"


def _min_deadwood_after_discard(hand11: list[dict]) -> int:
    """Minimum deadwood achievable by discarding exactly one card from an
    11-card hand (used by the AI to evaluate moves)."""
    best = None
    for i in range(len(hand11)):
        remaining = hand11[:i] + hand11[i + 1:]
        dv = best_arrangement(remaining)[2]
        if best is None or dv < best:
            best = dv
    return best if best is not None else 0


def ai_choose_discard(game: GinRummyGame, pid: str) -> tuple[int, bool]:
    """Choose which card to discard, and whether to knock.

    Heuristic: pick the discard that minimizes resulting deadwood; among ties,
    drop the highest-value card. Knock as soon as the post-discard deadwood is
    <= 10 (knock-immediately policy)."""
    seat = game.get(pid)
    hand = seat["hand"]
    best_idx = 0
    best_dead = None
    best_value = -1
    for i in range(len(hand)):
        remaining = hand[:i] + hand[i + 1:]
        dv = best_arrangement(remaining)[2]
        val = card_value(hand[i])
        # Prefer lower resulting deadwood; tie-break on discarding higher value.
        if (best_dead is None or dv < best_dead
                or (dv == best_dead and val > best_value)):
            best_dead = dv
            best_idx = i
            best_value = val
    knock = best_dead is not None and best_dead <= KNOCK_THRESHOLD
    return best_idx, knock


def ai_take_upcard(game: GinRummyGame, pid: str) -> bool:
    """Decide whether the AI takes the first upcard: take it only if it lowers
    our best achievable deadwood."""
    seat = game.get(pid)
    if not game.discard:
        return False
    top = game.discard[-1]
    cur = best_arrangement(seat["hand"])[2]
    trial = seat["hand"] + [dict(top)]
    return _min_deadwood_after_discard(trial) < cur


def ai_take_turn(game: GinRummyGame, pid: str) -> dict:
    """Play one complete AI action appropriate to the current phase.

    Returns a small dict describing what was done. The caller (cog) loops on
    ``game.turn`` to drive solo play. Legal-only by construction.
    """
    if game.turn != pid or game.phase == "gameover":
        return {"ok": False, "error": "Not the AI's turn."}

    if game.phase == "first_upcard":
        if ai_take_upcard(game, pid):
            game.take_upcard(pid)
            idx, knock = ai_choose_discard(game, pid)
            game.discard_card(pid, idx, knock=knock)
            return {"ok": True, "action": "take_upcard"}
        res = game.pass_upcard(pid)
        return {"ok": True, "action": "pass_upcard", **res}

    if game.phase == "draw":
        source = ai_choose_draw(game, pid)
        game.draw(pid, source)
        idx, knock = ai_choose_discard(game, pid)
        game.discard_card(pid, idx, knock=knock)
        return {"ok": True, "action": "draw_discard", "source": source}

    if game.phase == "discard":
        idx, knock = ai_choose_discard(game, pid)
        game.discard_card(pid, idx, knock=knock)
        return {"ok": True, "action": "discard"}

    return {"ok": False, "error": "No AI action for this phase."}
