"""Xtreme Hold'em strategy tips — the SINGLE source for every surface.

Three surfaces render these strings:
  * the prefix command table (``cogs/casino_views/xtreme_holdem_views.py``,
    pushed as per-player ephemerals),
  * the Activity solo game (``/api/xth/*``), and
  * the Activity multiplayer table (``your_tip`` on the WS state).

They all call the functions below, so advice never drifts between surfaces.
Output carries Discord markdown (``**bold**``); the Activity renders it with
``MdLite`` in ``activity/src/games/xtreme/TipBox.tsx``.

Two properties this module MUST keep:

* **Deterministic.** The multiplayer state is re-broadcast on every table event,
  and the cog recomputes the live tip each time. Phrasing variety therefore
  comes from hashing the actual cards (``_pick``), never from ``random`` — a
  random pick would make the tip flicker on every broadcast.
* **Short.** The Activity tip box is a small card. Two lines, occasionally
  three; never a wall of text.

The advice follows published Ultimate-Texas-Hold'em basic strategy (the game
this is modelled on), which is why the verdicts are stated flatly: with a fixed
paytable there is a correct action, and the player is paying us for it.
"""

from __future__ import annotations

import hashlib

from utils.casino_logic.poker_hands import evaluate_holdem_hand
from utils.ServerLeaderboard import (
    XTREME_HOLDEM_BLIND_PAYTABLE,
    XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE,
    XTREME_HOLDEM_SPADES_PAYTABLE,
)

RANK_ORDER = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
RANK_VAL = {r: i + 2 for i, r in enumerate(RANK_ORDER)}
VAL_RANK = {v: r for r, v in RANK_VAL.items()}
PLURAL = {
    2: 'Deuces', 3: 'Threes', 4: 'Fours', 5: 'Fives', 6: 'Sixes', 7: 'Sevens',
    8: 'Eights', 9: 'Nines', 10: 'Tens', 11: 'Jacks', 12: 'Queens',
    13: 'Kings', 14: 'Aces',
}

STRONG_HANDS = frozenset({
    "three_of_a_kind", "straight", "flush", "full_house",
    "four_of_a_kind", "straight_flush", "royal_flush",
})

# The play bet by phase, and the multiplier label the player sees on the button.
PHASE_LABEL = {"preflop": "4x", "flop": "2x", "river": "1x"}
PHASE_NAME = {"preflop": "Pre-Flop", "flop": "Flop", "river": "River"}


# ── small helpers ───────────────────────────────────────────────────────

def _suit(card: dict) -> str:
    """Normalised suit. The command game deals '♠️' (with the emoji variation
    selector), the Activity deals '♠' — same card, different bytes."""
    return str(card.get("suit", "")).replace("️", "")


def _key(cards) -> str:
    return "/".join(f"{c.get('rank')}{_suit(c)}" for c in (cards or []))


def _pick(pool: list[str], *seed_parts) -> str:
    """Deterministically choose one phrasing from *pool*.

    Seeded on the real cards so two different hands in the same situation read
    differently, while one hand re-rendered (or reconnected to) reads the same.
    """
    if not pool:
        return ""
    digest = hashlib.blake2b("|".join(str(p) for p in seed_parts).encode("utf-8"),
                             digest_size=8).digest()
    return pool[int.from_bytes(digest, "big") % len(pool)]


def hand_display(name: str) -> str:
    return str(name).replace("_", " ")


def hole_summary(hole) -> tuple[int, int, bool, bool, int]:
    """(high value, low value, suited, is pocket pair, rank gap)."""
    v1 = RANK_VAL[hole[0]['rank']]
    v2 = RANK_VAL[hole[1]['rank']]
    hi, lo = (v1, v2) if v1 >= v2 else (v2, v1)
    return hi, lo, _suit(hole[0]) == _suit(hole[1]), hi == lo, hi - lo


def hole_label(hole) -> str:
    """'A-10 suited' / 'pocket Jacks' / 'K-7 offsuit'."""
    hi, lo, suited, pair, _ = hole_summary(hole)
    if pair:
        return f"pocket {PLURAL[hi]}"
    return f"{VAL_RANK[hi]}-{VAL_RANK[lo]} {'suited' if suited else 'offsuit'}"


def _money(n: int) -> str:
    return f"{int(n):,}"


# ── basic strategy ──────────────────────────────────────────────────────

def preflop_action(hole) -> tuple[str, str]:
    """('play'|'check', situation code) for the 4x decision.

    Ultimate-Hold'em basic strategy: raise 4x with any pair 3-3+, any ace,
    K-5o+ (any suited king), Q-8o+ / Q-6s+, J-10o / J-8s+. Everything else
    checks — a check costs nothing but the option value of the bigger raise.
    """
    hi, lo, suited, pair, gap = hole_summary(hole)
    if pair:
        if hi >= 11:
            return "play", "premium_pair"
        if hi >= 7:
            return "play", "mid_pair"
        if hi >= 3:
            return "play", "small_pair"
        return "check", "deuces"
    if hi == 14:
        if lo >= 10:
            return "play", "big_ace_suited" if suited else "big_ace"
        return "play", "ace_rag_suited" if suited else "ace_rag"
    if hi == 13:
        return ("play", "king_ok") if (suited or lo >= 5) else ("check", "king_weak")
    if hi == 12:
        return ("play", "queen_ok") if ((suited and lo >= 6) or lo >= 8) else ("check", "queen_weak")
    if hi == 11:
        return ("play", "jack_ok") if ((suited and lo >= 8) or lo == 10) else ("check", "jack_weak")
    if suited and gap <= 1:
        return "check", "suited_connector"
    if suited:
        return "check", "suited_junk"
    if gap <= 2 and lo >= 8:
        return "check", "connector"
    return "check", "trash"


def _pair_is_hidden(hole, board) -> bool:
    """True when the pair uses at least one hole card (pocket pair, or a hole
    card that matches the board) rather than sitting on the board for everyone."""
    hi, _, _, pair, _ = hole_summary(hole)
    if pair:
        return True
    board_vals = {RANK_VAL[c['rank']] for c in board}
    return any(RANK_VAL[c['rank']] in board_vals for c in hole)


def _flush_draw(hole, board) -> tuple[bool, int]:
    """(four to a flush, best hole card in that suit — 0 if none of ours)."""
    cards = list(hole) + list(board)
    for s in {_suit(c) for c in cards}:
        if sum(1 for c in cards if _suit(c) == s) == 4:
            ours = [RANK_VAL[c['rank']] for c in hole if _suit(c) == s]
            return True, max(ours) if ours else 0
    return False, 0


def _straight_draw(hole, board) -> str:
    """'open' (8 outs), 'gutshot' (4 outs) or '' — using at least one hole card."""
    vals = sorted({RANK_VAL[c['rank']] for c in list(hole) + list(board)})
    if 14 in vals:
        vals = sorted(set(vals) | {1})
    hole_vals = {RANK_VAL[c['rank']] for c in hole}
    if 14 in hole_vals:
        hole_vals |= {1}
    best = ""
    for low in range(1, 11):
        window = [v for v in vals if low <= v < low + 5]
        if len(window) == 4 and hole_vals & set(window):
            span = max(window) - min(window)
            if span == 3 and 1 < low < 10:
                return "open"
            best = best or "gutshot"
    return best


def flop_action(hole, flop) -> tuple[str, str]:
    """('play'|'check', code) for the 2x decision.

    Basic strategy bets 2x with two pair or better, with any *hidden* pair, and
    with four to a flush that includes a 10-or-better hole card. Everything else
    checks and takes a free look at the river.
    """
    made, _ = evaluate_holdem_hand(list(hole) + list(flop))
    if made in STRONG_HANDS:
        return "play", "monster"
    if made == "two_pair":
        return "play", "two_pair"
    if made == "one_pair":
        if not _pair_is_hidden(hole, flop):
            return "check", "board_pair"
        hi, _, _, pocket, _ = hole_summary(hole)
        board_hi = max(RANK_VAL[c['rank']] for c in flop)
        if pocket:
            return "play", "overpair" if hi > board_hi else "underpair"
        paired = max(RANK_VAL[c['rank']] for c in hole
                     if RANK_VAL[c['rank']] in {RANK_VAL[b['rank']] for b in flop})
        if paired == board_hi:
            return "play", "top_pair"
        return "play", "weak_hidden_pair"
    draw, top = _flush_draw(hole, flop)
    if draw and top >= 10:
        return "play", "big_flush_draw"
    if draw:
        return "check", "small_flush_draw"
    straight = _straight_draw(hole, flop)
    if straight == "open":
        return "check", "open_ender"
    if straight == "gutshot":
        return "check", "gutshot"
    hi, lo, _, _, _ = hole_summary(hole)
    if lo > max(RANK_VAL[c['rank']] for c in flop):
        return "check", "overcards"
    return "check", "flop_air"


def river_action(hole, board) -> tuple[str, str]:
    """('play'|'fold', code) for the last 1x / fold decision.

    Folding forfeits the Ante and the X-tra Bonus — two units — while the 1x
    only risks one more, so the call breaks even around a 20% win rate. That is
    why almost everything with a hidden pair calls and only true air folds.
    """
    made, my_score = evaluate_holdem_hand(list(hole) + list(board))
    board_made, board_score = evaluate_holdem_hand(list(board))
    if my_score <= board_score:
        # The board plays: nothing in your hand improves on it.
        if board_made in STRONG_HANDS:
            return "play", "board_plays_strong"
        return "fold", "board_plays_weak"
    if made in STRONG_HANDS or made == "two_pair":
        return "play", "made_strong"
    if made == "one_pair" and _pair_is_hidden(hole, board):
        hi, _, _, pocket, _ = hole_summary(hole)
        board_hi = max(RANK_VAL[c['rank']] for c in board)
        if pocket and hi > board_hi:
            return "play", "river_overpair"
        return "play", "river_hidden_pair"
    if made == "one_pair":
        return "fold", "river_board_pair"
    return "fold", "river_air"


# ── board texture ───────────────────────────────────────────────────────

def board_read(board) -> str:
    """One short read on the community cards — the thing a human would say
    looking at the flop. Returns '' when the board is unremarkable."""
    if len(board) < 3:
        return ""
    vals = sorted((RANK_VAL[c['rank']] for c in board), reverse=True)
    suits = [_suit(c) for c in board]
    counts = {s: suits.count(s) for s in set(suits)}
    top_suit = max(counts.values())
    reads: list[str] = []
    if len(set(vals)) < len(vals):
        reads.append("The board is paired — full houses and trips are live for the dealer too.")
    if top_suit >= len(board) - 1 and top_suit >= 3:
        reads.append("Three-plus of one suit out there; flushes are the danger.")
    window = [v for v in set(vals) if vals[0] - 4 <= v <= vals[0]]
    if len(window) >= 3 and vals[0] - min(window) <= 4:
        reads.append("Connected board — straights get there easily.")
    if vals[0] <= 9:
        reads.append("Low, ragged board: an unpaired dealer often has nothing here.")
    elif min(vals) >= 10:
        reads.append("All broadway — the dealer's random cards connect with this a lot.")
    if not reads:
        return ""
    return _pick(reads, _key(board), "read")


# ── coaching nuggets (rotated, never twice in one tip) ──────────────────

_NUGGETS = [
    "The Ante only pushes when the dealer misses a pair — the Play bet still wins or loses on its own.",
    "Every check halves your best raise: 4x → 2x → 1x. You never get the 4x back.",
    "Folding costs the Ante **and** the X-tra Bonus. The 1x call only needs about a 1-in-5 win rate to beat that.",
    "The X-tra Bonus pays nothing on a pair or two pair — Straight and up is where it lives.",
    "Side bets resolve on their own: Player Bonus and Spadez pay even when the dealer beats you.",
    "The dealer makes no decisions here. Your whole edge is *when* you raise.",
    "Raising 4x with a small favourite is still right — the alternative isn't folding, it's paying the same Ante for a smaller raise later.",
    "A raise is never called or re-raised. Bet size is the only lever you have.",
    "Hidden pairs (one of yours plus the board) are worth far more than a pair sitting on the board for both of you.",
    "Beating the dealer with the board alone is a push at best — you need a card in your hand to play.",
    "Big hands are made by the last two cards more often than people think; a checked flop isn't a lost hand.",
    "Suited hole cards are only worth about 2% extra on their own. Don't raise 4x on suitedness alone.",
    "The 4x raise is the single biggest edge in the game — skipping it with a raising hand is the most expensive mistake available.",
    "Losing a correctly-played hand isn't a mistake. Grade the decision, not the result.",
]


def _nugget(*seed) -> str:
    return _pick(_NUGGETS, *seed)


# ── pre-flop tip ────────────────────────────────────────────────────────

_PREFLOP_VERDICT: dict[str, list[str]] = {
    "premium_pair": [
        "🔥 **Raise 4x** — {hand} is about as good as it gets before the flop.",
        "🔥 **Raise 4x.** {hand} is a big favourite unimproved; take the maximum raise while it's on offer.",
        "🔥 **Max raise.** You'll rarely have a better 4x than {hand}.",
        "🔥 **Raise 4x** — {hand}. Nothing about the flop changes this; get the money in.",
    ],
    "mid_pair": [
        "💪 **Raise 4x** — {hand} is already ahead of two random cards.",
        "💪 **Raise 4x.** A made pair beats the dealer's unpaired hands outright, and {hand} is comfortably in that group.",
        "💪 **Take the 4x** with {hand} — you're the favourite right now and the price never gets better.",
    ],
    "small_pair": [
        "🎯 **Raise 4x** — even {hand} is a raise. Any pair from Threes up wants the maximum.",
        "🎯 **Raise 4x.** {hand} is small, but a pair still beats ace-high, and you'll flop a set often enough to matter.",
        "🎯 **4x it.** Small pairs feel thin; the maths still says raise anything Threes or better.",
    ],
    "deuces": [
        "🤔 **Check** — {hand} is the one pair basic strategy won't raise. Almost every board puts an overcard out.",
        "🤔 **Check.** Pocket Deuces are the cutoff: every other pair raises, this one takes the free look.",
    ],
    "big_ace_suited": [
        "🔥 **Raise 4x** — {hand}. Top pair, flush and straight equity all in one hand.",
        "🔥 **Raise 4x** with {hand}: a big ace that also makes the nut flush is a premium holding.",
        "🔥 **Max raise.** {hand} is the kind of hand the 4x exists for.",
    ],
    "big_ace": [
        "💪 **Raise 4x** — {hand}. A big ace with a real kicker plays well against anything.",
        "💪 **Raise 4x.** When you pair the ace you're usually ahead with {hand}, and you dominate the dealer's weaker aces.",
        "💪 **Take the 4x** — {hand} out-kicks most of the hands that pair with it.",
    ],
    "ace_rag_suited": [
        "💪 **Raise 4x** — any ace raises, and {hand} adds the flush.",
        "💪 **Raise 4x.** The kicker is thin, but {hand} still makes the nut flush and top pair.",
        "💪 **4x.** Ace-high alone wins enough pre-flop hands to justify the raise; suited is a bonus.",
    ],
    "ace_rag": [
        "💪 **Raise 4x** — {hand}. Every ace is a 4x raise, weak kicker included.",
        "💪 **Raise 4x.** {hand} looks scruffy, but ace-high beats a lot of what the dealer shows up with.",
        "💪 **4x it.** The rule is simple: any ace, always.",
    ],
    "king_ok": [
        "💪 **Raise 4x** — {hand} clears the king threshold (any suited king, K-5 or better offsuit).",
        "💪 **Raise 4x.** Kings this strong pair top of board often enough to be a clear raise.",
        "💪 **Take the 4x** with {hand} — it's on the right side of the K-5 line.",
    ],
    "king_weak": [
        "🤔 **Check** — {hand} is just under the line. Offsuit kings need a 5 or better to raise.",
        "🤔 **Check.** {hand} makes top pair with a kicker that keeps losing. Take the free card.",
    ],
    "queen_ok": [
        "💪 **Raise 4x** — {hand} makes the queen cut (Q-8 offsuit, Q-6 suited).",
        "💪 **Raise 4x.** It's not pretty, but {hand} is a raising hand by the book.",
        "💪 **4x.** {hand} sits just inside the queen threshold — raise it.",
    ],
    "queen_weak": [
        "🤔 **Check** — {hand} misses the Q-8 / Q-6 suited threshold. Free card instead.",
        "🤔 **Check.** {hand} is dominated by most of the queens that call you. See the flop.",
    ],
    "jack_ok": [
        "💪 **Raise 4x** — {hand} is a raise (J-10 offsuit, J-8 suited and up).",
        "💪 **Raise 4x.** {hand} scrapes into the raising range with straight and pair equity.",
    ],
    "jack_weak": [
        "🤔 **Check** — {hand} is below the jack threshold. Don't pay 4x for it.",
        "🤔 **Check.** {hand} plays fine cheaply and badly for four antes.",
    ],
    "suited_connector": [
        "🤔 **Check** — {hand} needs a flop. Lovely to play, not worth 4x cold.",
        "🤔 **Check.** {hand} is all potential and no made hand; take the free look.",
    ],
    "suited_junk": [
        "🤔 **Check** — {hand} is suited and that's about it. Not a 4x hand.",
        "❌ **Check.** Suitedness is worth roughly 2%; {hand} needs a lot more than that.",
    ],
    "connector": [
        "🤔 **Check** — {hand} wants to see three cards before it commits.",
        "🤔 **Check.** {hand} makes straights, but only after a flop you haven't seen.",
    ],
    "trash": [
        "❌ **Check** — {hand} is a fold-equivalent here. Save the 4x for a hand that wants it.",
        "❌ **Check.** Nothing in {hand} is worth four antes. Let the board decide.",
        "❌ **Check.** {hand} is exactly the hand the 2x and 1x bets exist for.",
    ],
}

_PREFLOP_WHY: dict[str, list[str]] = {
    "premium_pair": [
        "You're roughly an 80% favourite against two random cards, and you'll still be ahead on most flops.",
        "Only a bigger pair or a lucky board beats you — that's a small slice of the dealer's hands.",
    ],
    "mid_pair": [
        "The dealer misses a pair well over half the time; you already have one.",
        "You're ahead of every unpaired hand and you flop a set about 1 in 8.",
    ],
    "small_pair": [
        "You're still a favourite pre-flop, and the 1-in-8 set flop is where the X-tra Bonus money comes from.",
        "The risk is overcards, not the dealer's pair — and the 2x/1x bets are worse prices for the same hand.",
    ],
    "big_ace_suited": [
        "Roughly a third of flops give you top pair, a flush draw, or both.",
        "You dominate every weaker ace and every weaker card of your suit.",
    ],
    "big_ace": [
        "Pairing the ace here wins outright most of the time; that alone justifies the raise.",
        "The kicker matters: this beats the aces that beat everyone else's aces.",
    ],
    "ace_rag": [
        "Ace-high with no pair still beats king-high and below — that's a lot of dealer hands.",
        "You need no help to be ahead of most of the deck.",
    ],
    "ace_rag_suited": [
        "The flush you make is the nuts, and ace-high already leads unpaired dealer hands.",
        "Being suited turns the weakest raising hands into the ones with the biggest upside.",
    ],
    "king_ok": [
        "Top pair with this kicker holds up against the dealer's random second card often enough.",
        "The threshold is about kicker strength, not the king — and yours clears it.",
    ],
    "king_weak": [
        "You'd be raising four antes for a hand that mostly makes second-best top pair.",
        "The free card costs you the bigger raise, not the hand.",
    ],
    "queen_weak": [
        "Queens with a small kicker make exactly the hands you can't call the river with.",
        "Checking keeps you in cheaply and lets the flop tell you where you are.",
    ],
    "jack_weak": [
        "Nothing here is a favourite yet, and it'll cost four antes to find out.",
        "This is a hand that wants a flop, not a commitment.",
    ],
    "suited_connector": [
        "Straight and flush draws are worth a lot — but only after you've seen a flop.",
        "You have zero showdown value right now; that's what the free card is for.",
    ],
    "trash": [
        "Checking here is free. There's no fold before the flop, so nothing is lost by waiting.",
        "Give the board a chance to hand you a hidden pair; then the 2x is available.",
    ],
}


def preflop_tip(hole, *, hcb_bet: int = 0, hcb_mult: int = 0, ante: int = 0) -> str:
    """Two-to-three line pre-flop read: verdict, reasoning, occasional context."""
    if not hole or len(hole) < 2:
        return "Waiting for your hole cards…"
    action, code = preflop_action(hole)
    seed = (_key(hole), "preflop")
    label = hole_label(hole)
    lines = [_pick(_PREFLOP_VERDICT.get(code, _PREFLOP_VERDICT["trash"]), *seed, "verdict").format(hand=label)]

    why = _PREFLOP_WHY.get(code)
    if why:
        lines.append(_pick(why, *seed, "why"))
    else:
        lines.append(_nugget(*seed, "why"))

    if ante > 0 and action == "play":
        lines.append(f"*The 4x costs {_money(ante * 4)} on top of the {_money(ante * 2)} already out there.*")
    elif hcb_bet > 0 and hcb_mult > 0:
        lines.append(f"🃏 *Hole Card Bonus is already locked in for +{_money(hcb_bet * hcb_mult)}, whatever the hand does.*")
    else:
        lines.append(f"*{_nugget(*seed, 'nugget')}*")
    return "\n".join(lines)


# ── flop tip ────────────────────────────────────────────────────────────

_FLOP_VERDICT: dict[str, list[str]] = {
    "monster": [
        "🔥 **Bet 2x** — you flopped **{made}**. Get the extra money in while you're this far ahead.",
        "🔥 **Bet 2x.** **{made}** on the flop is not a hand to slow-play; there's no raise coming later.",
        "🔥 **Bet 2x** — **{made}**. The 1x on the river pays half as much for the same hand.",
    ],
    "two_pair": [
        "💪 **Bet 2x** — two pair wins at showdown far more often than it loses.",
        "💪 **Bet 2x.** Two pair is a clear raise on the flop; waiting only costs you half the bet.",
    ],
    "overpair": [
        "💪 **Bet 2x** — your pocket pair is over the whole board. Hidden and ahead.",
        "💪 **Bet 2x.** An overpair the dealer can't see is exactly the hand that wants the 2x.",
    ],
    "underpair": [
        "💪 **Bet 2x** — it's an underpair, but it's a *hidden* pair, and those raise on the flop.",
        "💪 **Bet 2x.** Below the board is uncomfortable; the maths still prefers the raise to a free card.",
    ],
    "top_pair": [
        "💪 **Bet 2x** — top pair with one of your cards. Usually good against a single dealer hand.",
        "💪 **Bet 2x.** You pair the top of the board and the dealer has to beat it blind.",
    ],
    "weak_hidden_pair": [
        "💪 **Bet 2x** — middle/bottom pair, but it's hidden, and hidden pairs raise here.",
        "💪 **Bet 2x.** Not glamorous. It still beats every unpaired hand the dealer can hold.",
    ],
    "board_pair": [
        "🤔 **Check** — that pair is on the board, so the dealer has it too. You're playing a kicker.",
        "🤔 **Check.** A board pair is shared, not yours. Nothing to raise with yet.",
    ],
    "big_flush_draw": [
        "💪 **Bet 2x** — four to a flush with a big card in it. That draw is worth the raise.",
        "💪 **Bet 2x.** Flush draws headed by a 10 or better are the one draw basic strategy raises.",
    ],
    "small_flush_draw": [
        "🤔 **Check** — flush draw, but with a small card. Take the two free cards.",
        "🤔 **Check.** Four to a flush is about 35% by the river; without a big card it isn't a 2x.",
    ],
    "open_ender": [
        "🤔 **Check** — open-ended straight draw. Eight outs, twice: around 32%.",
        "🤔 **Check.** Big draw, no made hand. The free card is the value here.",
    ],
    "gutshot": [
        "🤔 **Check** — gutshot only. Four outs isn't worth two antes.",
        "🤔 **Check.** One card fills it and you'll miss most of the time.",
    ],
    "overcards": [
        "🤔 **Check** — two overcards, nothing made. Pairing either one on the turn or river gets you paid.",
        "🤔 **Check.** You're behind any pair right now; the river 1x is still available.",
    ],
    "flop_air": [
        "❌ **Check** — the flop missed you completely. Don't buy in at 2x.",
        "❌ **Check.** Nothing made, nothing drawing. Take the free look and decide on the river.",
    ],
}


def flop_tip(hole, community, *, ante: int = 0, hcb_bet: int = 0, hcb_mult: int = 0) -> str:
    """Flop read — the 2x decision, plus a board-texture note when there is one."""
    if not community or len(community) < 3 or not hole or len(hole) < 2:
        return "Waiting for the flop…"
    flop = list(community)[:3]
    action, code = flop_action(hole, flop)
    made, _ = evaluate_holdem_hand(list(hole) + flop)
    seed = (_key(hole), _key(flop), "flop")
    lines = [_pick(_FLOP_VERDICT.get(code, _FLOP_VERDICT["flop_air"]), *seed, "verdict")
             .format(made=hand_display(made), hand=hole_label(hole))]

    read = board_read(flop)
    if read:
        lines.append(read)
    elif action == "play" and ante > 0:
        lines.append(f"The 2x costs {_money(ante * 2)}; the same hand only raises {_money(ante)} on the river.")
    else:
        lines.append(_nugget(*seed, "why"))

    if action == "check":
        lines.append("*Checking is free — you keep the 1x and the fold, and the board owes you two more cards.*")
    return "\n".join(lines)


# ── river tip ───────────────────────────────────────────────────────────

_RIVER_VERDICT: dict[str, list[str]] = {
    "made_strong": [
        "💪 **Bet 1x** — **{made}**. This is a value call every time.",
        "💪 **Bet 1x.** With **{made}** the only mistake left is folding it.",
        "💪 **Bet 1x** — **{made}** beats the overwhelming majority of dealer hands.",
    ],
    "river_overpair": [
        "💪 **Bet 1x** — your pocket pair is still over the board. Call it off.",
        "💪 **Bet 1x.** Hidden overpair on the river is a comfortable call.",
    ],
    "river_hidden_pair": [
        "💪 **Bet 1x** — you have a hidden pair, and hidden pairs call the river.",
        "💪 **Bet 1x.** It's marginal, but folding forfeits two units to save one.",
        "💪 **Bet 1x** — any pair using one of your cards is enough at this price.",
    ],
    "river_board_pair": [
        "❌ **Fold** — the only pair out there is on the board, so the dealer holds it too.",
        "❌ **Fold.** You're playing a kicker against two live cards. That's the fold.",
    ],
    "board_plays_strong": [
        "💪 **Bet 1x** — the board plays and it's strong; the dealer needs real help to beat it.",
        "💪 **Bet 1x.** Neither of your cards improves this, but the board is good enough to call with.",
    ],
    "board_plays_weak": [
        "❌ **Fold** — you're playing the board, and it isn't strong enough to hold up.",
        "❌ **Fold.** Nothing in your hand beats the five cards everyone can see. Cut it here.",
    ],
    "river_air": [
        "❌ **Fold** — no pair, no draw left to make. Save the 1x.",
        "❌ **Fold.** This is one of the rare hands where folding is genuinely the profitable line.",
        "❌ **Fold** — the dealer qualifies with a pair often enough that high card is a loser.",
    ],
}

_RIVER_WHY: dict[str, list[str]] = {
    "river_hidden_pair": [
        "Folding costs the Ante and the X-tra Bonus; the 1x only needs to win about 1 in 5 to be better.",
        "Marginal calls are still calls at these odds — folding is the expensive option here.",
    ],
    "river_board_pair": [
        "The dealer sees the same pair you do and gets two fresh cards to beat your kicker with.",
        "You need a card in your own hand to play. This hand has none.",
    ],
    "river_air": [
        "Fold and you lose two units; call and you'd need roughly a 20% win rate to do better. High card isn't close.",
        "The dealer pairs up often enough that this can't get to 20%.",
    ],
    "board_plays_weak": [
        "At best you tie the dealer; any hole card that pairs the board beats you.",
        "Playing the board caps you at a push and leaves plenty of ways to lose.",
    ],
    "board_plays_strong": [
        "You can only be beaten if the dealer's own cards improve on what everyone can see.",
        "A push is the floor on most of these, and the X-tra Bonus still pays on Straight+.",
    ],
}


def river_tip(hole, community, *, ante: int = 0, hcb_bet: int = 0, hcb_mult: int = 0) -> str:
    """River read — the last 1x-or-fold decision, with the fold price attached."""
    if not community or len(community) < 5 or not hole or len(hole) < 2:
        return "Waiting for the river…"
    board = list(community)[:5]
    action, code = river_action(hole, board)
    made, _ = evaluate_holdem_hand(list(hole) + board)
    seed = (_key(hole), _key(board), "river")
    lines = [_pick(_RIVER_VERDICT.get(code, _RIVER_VERDICT["river_air"]), *seed, "verdict")
             .format(made=hand_display(made), hand=hole_label(hole))]

    why = _RIVER_WHY.get(code)
    if why:
        lines.append(_pick(why, *seed, "why"))
    else:
        read = board_read(board)
        lines.append(read or _nugget(*seed, "why"))

    if ante > 0:
        if action == "play":
            lines.append(f"*Risking {_money(ante)} more to keep the {_money(ante * 2)} already committed.*")
        else:
            lines.append(f"*Folding gives up {_money(ante * 2)} now rather than {_money(ante * 3)} at showdown.*")
    return "\n".join(lines)


def phase_tip(stage: str, hole, community, *, hcb_bet: int = 0, hcb_mult: int = 0,
              ante: int = 0) -> str | None:
    """Dispatch to the right per-phase tip. ``None`` outside a decision phase."""
    if not hole or len(hole) < 2:
        return None
    if stage == "preflop":
        return preflop_tip(hole, hcb_bet=hcb_bet, hcb_mult=hcb_mult, ante=ante)
    if stage == "flop":
        return flop_tip(hole, community or [], ante=ante, hcb_bet=hcb_bet, hcb_mult=hcb_mult)
    if stage == "river":
        return river_tip(hole, community or [], ante=ante, hcb_bet=hcb_bet, hcb_mult=hcb_mult)
    return None


# ── seat adapters (prefix-command TablePlayerState / activity shim) ─────

def _mp_preflop_tip(p) -> str:
    return preflop_tip(p.hole_cards, hcb_bet=getattr(p, "hcb_bet", 0) or 0,
                       hcb_mult=getattr(p, "_hcb_mult", 0) or 0,
                       ante=getattr(p, "ante", 0) or 0)


def _mp_flop_tip(p, community) -> str:
    return flop_tip(p.hole_cards, community, ante=getattr(p, "ante", 0) or 0,
                    hcb_bet=getattr(p, "hcb_bet", 0) or 0,
                    hcb_mult=getattr(p, "_hcb_mult", 0) or 0)


def _mp_river_tip(p, community) -> str:
    return river_tip(p.hole_cards, community, ante=getattr(p, "ante", 0) or 0,
                     hcb_bet=getattr(p, "hcb_bet", 0) or 0,
                     hcb_mult=getattr(p, "_hcb_mult", 0) or 0)


# ── showdown recap + strategy ───────────────────────────────────────────

def describe_hole_cards(cards: list[dict]) -> str:
    """'**A-K suited**' — used by the Hole Card Bonus recap."""
    if not cards or len(cards) < 2:
        return "your hole cards"
    r1, r2 = cards[0]['rank'], cards[1]['rank']
    suited = _suit(cards[0]) == _suit(cards[1])
    if r1 == r2:
        return f"pocket **{PLURAL[RANK_VAL[r1]]}**"
    if RANK_ORDER.index(r1) < RANK_ORDER.index(r2):
        r1, r2 = r2, r1
    return f"**{r1}-{r2}{' suited' if suited else ''}**"


_DECISION_PRAISE = [
    "**Decision check**: {what} was the book play. {aside}",
    "**Decision check**: {what} — exactly right. {aside}",
    "**Decision check**: correct line. {what}. {aside}",
]

_DECISION_FIX = [
    "**Decision check**: {what}",
    "**Decision check** — one to change: {what}",
    "**Decision check**: {what} Worth remembering for next time.",
]


def _review_decisions(*, hole, community, play_bet, ante, folded) -> str:
    """One line grading the line actually taken against basic strategy.

    Deliberately independent of whether the hand *won*: the whole point is that
    a correctly-played loser is not a mistake.
    """
    if not hole or len(hole) < 2:
        return ""
    board = list(community or [])
    seed = (_key(hole), _key(board), "review")
    label = hole_label(hole)
    pre_action, _ = preflop_action(hole)

    if folded:
        if len(board) >= 5:
            act, _ = river_action(hole, board[:5])
            if act == "play":
                return _pick(_DECISION_FIX, *seed).format(
                    what=f"folding {label} there gave up two units to save one — that hand was worth the 1x.")
            return _pick(_DECISION_PRAISE, *seed).format(
                what="the fold", aside="Folding is rare in this game, and that was one of the spots for it.")
        return ""

    if play_bet <= 0 or ante <= 0:
        return ""

    if play_bet >= ante * 4:
        if pre_action == "play":
            return _pick(_DECISION_PRAISE, *seed).format(
                what=f"raising 4x with {label}", aside="The 4x is the best price you'll ever get on a hand.")
        return _pick(_DECISION_FIX, *seed).format(
            what=f"{label} isn't in the 4x range (pairs 3-3+, any ace, K-5o+, Q-8o+, J-10). A check keeps it cheap.")

    if play_bet >= ante * 2:
        if pre_action == "play":
            return _pick(_DECISION_FIX, *seed).format(
                what=f"{label} was a 4x raise pre-flop — betting it at 2x paid half as much for the same hand.")
        if len(board) >= 3:
            act, _ = flop_action(hole, board[:3])
            if act == "play":
                return _pick(_DECISION_PRAISE, *seed).format(
                    what="checking pre-flop and raising the flop", aside="That's the line the flop was asking for.")
            return _pick(_DECISION_FIX, *seed).format(
                what="the flop didn't give you a hidden pair or a big flush draw — that one checks through to the river.")
        return ""

    # 1x — the river call.
    if pre_action == "play":
        return _pick(_DECISION_FIX, *seed).format(
            what=f"{label} wanted the 4x pre-flop. Reaching the river with it turned a 4-unit raise into a 1-unit one.")
    if len(board) >= 5:
        act, _ = river_action(hole, board[:5])
        if act == "play":
            return _pick(_DECISION_PRAISE, *seed).format(
                what="checking twice and calling the 1x", aside="Cheap route to showdown with a hand that needed one.")
        return _pick(_DECISION_FIX, *seed).format(
            what="that river was a fold — no hidden pair means the 1x is money after bad money.")
    return ""


def build_showdown_tips(
    *,
    p_hand_name: str,
    d_hand_name: str,
    dealer_qualifies: bool,
    won: bool,
    folded: bool,
    play_bet: int,
    ante: int,
    blind: int,
    trips_bet: int,
    spades_bet: int,
    hcb_bet: int,
    hcb_mult: int,
    spin_bet: int,
    spin_triggered: bool,
    player_cards: list[dict],
    all_cards: list[dict],
    community: list[dict] | None = None,
) -> tuple[str, str]:
    """Return ``(recap, strategy)``.

    *recap* is factual what-happened and is always safe to show. *strategy* is
    coaching and is gated behind the player's tips opt-in. ``community`` is
    optional only for backwards compatibility — pass it and the strategy text
    gains a decision review.
    """
    recap: list[str] = []
    strategy: list[str] = []
    seed = (_key(player_cards), _key(all_cards), "showdown")

    # ── Dealer qualification → recap ────────────────────────────────
    if not dealer_qualifies:
        if won:
            recap.append(_pick([
                "**Dealer didn't qualify** (needed a Pair or better) — your Ante pushes, but the Play bet still pays 1:1.",
                "**Dealer missed the qualifier.** Ante comes back untouched; the Play bet wins anyway.",
            ], *seed, "dq_win"))
        elif not folded:
            recap.append(_pick([
                "**Dealer didn't qualify** — the Ante is returned even though the dealer's hand was better.",
                "**No qualifier for the dealer**, so the Ante pushes and only the Play and X-tra ride on the result.",
            ], *seed, "dq_loss"))
    elif not won and not folded:
        recap.append(_pick([
            f"Dealer qualified with **{hand_display(d_hand_name)}** and won the hand — Ante and Play both go.",
            f"**{hand_display(d_hand_name)}** for the dealer, and it qualified. That's the full main-game loss.",
        ], *seed, "dq_beat"))

    # ── X-tra Bonus → recap ─────────────────────────────────────────
    if won and p_hand_name in XTREME_HOLDEM_BLIND_PAYTABLE:
        mult = XTREME_HOLDEM_BLIND_PAYTABLE[p_hand_name]
        recap.append(
            f"**X-tra Bonus**: {hand_display(p_hand_name)} pays **{mult}x** "
            f"(+{_money(int(blind * mult))}) — Straight and up is where this one lives."
        )
    elif won:
        recap.append("**X-tra Bonus**: pushed — it needs a Straight or better on a winning hand.")
    elif p_hand_name in XTREME_HOLDEM_BLIND_PAYTABLE:
        mult = XTREME_HOLDEM_BLIND_PAYTABLE[p_hand_name]
        recap.append(
            f"Your **{hand_display(p_hand_name)}** was worth **{mult}x** on the X-tra Bonus — "
            f"but it only cashes when you beat the dealer."
        )

    # ── Hole Card Bonus → recap (hit or notable near-miss) ──────────
    if hcb_bet > 0:
        if hcb_mult > 0:
            recap.append(f"🃏 **HCB hit**: {describe_hole_cards(player_cards)} → "
                         f"**{hcb_mult}x** (+{_money(int(hcb_bet * hcb_mult))}).")
        elif player_cards and len(player_cards) >= 2:
            r1, r2 = player_cards[0]['rank'], player_cards[1]['rank']
            suited = _suit(player_cards[0]) == _suit(player_cards[1])
            if RANK_ORDER.index(r1) < RANK_ORDER.index(r2):
                r1, r2 = r2, r1
            if r1 == 'A' and r2 in ('Q', 'J') and not suited:
                recap.append(f"🃏 **HCB**: A-{r2} offsuit just misses — suited A-{r2}, or A-K either way, is the payout.")
            elif suited and r1 == 'Q' and r2 == 'J':
                recap.append("🃏 **HCB**: Q-J suited is pretty but doesn't qualify — K-J suited is the lowest suited payout.")

    # ── Player Bonus (trips) ────────────────────────────────────────
    active_sides = sum(1 for b in (trips_bet, spades_bet, spin_bet) if b > 0)
    if trips_bet > 0:
        pb_mult = XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE.get(p_hand_name, 0)
        if pb_mult > 0:
            recap.append(
                f"🃏 **Player Bonus**: **{pb_mult}:1** on your {hand_display(p_hand_name)} "
                f"(+{_money(int(trips_bet * pb_mult))}) — it pays on hand strength alone, dealer irrelevant."
            )
        elif p_hand_name == "two_pair":
            recap.append("🃏 **Player Bonus**: two pair is one card short of qualifying (needs three of a kind or better).")
        elif active_sides <= 1:
            strategy.append("**Player Bonus**: miss (needs 3-of-a-kind+). Steep house edge, but it's where the 500:1 Royal lives.")
        else:
            strategy.append("**Player Bonus**: miss (needs 3-of-a-kind+).")

    # ── Spadez ──────────────────────────────────────────────────────
    if spades_bet > 0:
        spade_count = sum(1 for c in all_cards if _suit(c) == '♠')
        sp_mult = XTREME_HOLDEM_SPADES_PAYTABLE.get(spade_count, 0)
        if sp_mult > 0:
            recap.append(f"♠️ **Spadez**: {spade_count} spades across all nine cards → "
                         f"**{sp_mult}:1** (+{_money(int(spades_bet * sp_mult))})!")
        elif spade_count == 4:
            recap.append(f"♠️ **Spadez**: {spade_count} spades — one short of the threshold.")
        elif active_sides <= 1:
            strategy.append(f"**Spadez**: {spade_count} spades (needed 5+). Nine cards average about 2.25 spades, "
                            f"so this is a rare-hit, big-pay bet.")
        else:
            strategy.append(f"**Spadez**: {spade_count} spades (needed 5+).")

    # ── Bonus Spin ──────────────────────────────────────────────────
    if spin_bet > 0:
        if spin_triggered:
            recap.append("🎡 **Bonus Spin**: triggered — the wheel pays on top of the main result.")
        elif active_sides <= 1:
            strategy.append("**Bonus Spin**: no trigger. It wants a pocket pair, or a flop containing "
                            "trips/a straight/a flush.")
        else:
            strategy.append("**Bonus Spin**: no trigger (needs a pocket pair or a qualifying flop).")

    # ── Decision review → strategy ──────────────────────────────────
    review = _review_decisions(hole=player_cards, community=community,
                               play_bet=play_bet, ante=ante, folded=folded)
    if review:
        strategy.append(review)

    if not recap and not strategy:
        strategy.append(_nugget(*seed, "fallback"))
    elif not strategy:
        strategy.append(f"*{_nugget(*seed, 'closer')}*")

    return "\n".join(recap), "\n".join(strategy)


# Historic name kept so existing imports keep working.
_build_showdown_tips = build_showdown_tips
_describe_hole_cards = describe_hole_cards
