"""Pure lottery draw resolution — no Discord, no balances.

A real winning number is drawn every night. Each ticket wins a house-funded
consolation prize based on its TRAILING-digit (suffix) match depth; an exact
5-digit match takes the jackpot pot. On a "must-be-won" night with no exact
match, the pot rolls DOWN to the deepest partial-match tier that has holders
(or splits among everyone who played if nobody matched even one digit).

``compute_draw`` returns a plan the cog applies (currency moves, luck/pact
adjustments, audit, announce). Kept pure so the matching/tier/rolldown logic is
unit-testable without the cog.
"""

from __future__ import annotations

from utils.constants import LOTTERY_CONSOLATION_PRIZES


def suffix_match_depth(ticket_number: str, winning_number: str) -> int:
    """How many trailing digits of ``ticket_number`` match ``winning_number``."""
    depth = 0
    for a, b in zip(reversed(str(ticket_number)), reversed(str(winning_number))):
        if a == b:
            depth += 1
        else:
            break
    return depth


def compute_draw(tickets: list[dict], winning_number: str, pot: int,
                 ticket_price: int, *, must_win: bool,
                 prizes: dict[int, int] | None = None) -> dict:
    """Resolve a draw against ``winning_number``.

    Returns:
        consolation:        {uid: house-funded prize Bucks}  (suffix depths 1-4)
        consolation_tickets:{uid: [(depth, prize), ...]}     (per winning ticket)
        exact_winners:      [uid, ...]   unique holders of the exact number (jackpot)
        jackpot_winners:    [uid, ...]   who splits the pot (exact, or rolldown)
        rolldown_tier:      int | "all" | None   (set only when a rolldown happened)
        tier_ticket_counts: {depth: n}   tickets at each depth (1-5), for the recap
        participants:       [uid, ...]   everyone who held a ticket
    """
    prizes = prizes or LOTTERY_CONSOLATION_PRIZES
    # The exact-match depth is however wide tonight's number is, NOT a constant:
    # this used to be a hardcoded 5, so widening the Quick Pick to 7 digits sent
    # a jackpot ticket down the consolation branch and blew up on a missing
    # prize tier. Deriving it from the draw keeps this function width-agnostic.
    exact_depth = len(str(winning_number))
    participants: list[int] = []
    seen: set[int] = set()
    consolation: dict[int, int] = {}
    consolation_tickets: dict[int, list[tuple[int, int]]] = {}
    exact_winners: list[int] = []
    exact_seen: set[int] = set()
    tier_ticket_counts: dict[int, int] = {d: 0 for d in range(1, exact_depth + 1)}
    # partial depths → set of holder uids, for rolldown selection.
    tier_holders: dict[int, list[int]] = {d: [] for d in range(1, exact_depth)}
    tier_holder_seen: dict[int, set[int]] = {d: set() for d in range(1, exact_depth)}

    for t in tickets:
        uid = int(t["user_id"])
        if uid not in seen:
            seen.add(uid)
            participants.append(uid)
        depth = suffix_match_depth(t["number"], winning_number)
        if depth >= 1:
            tier_ticket_counts[depth] = tier_ticket_counts.get(depth, 0) + 1
        if depth >= exact_depth:
            if uid not in exact_seen:
                exact_seen.add(uid)
                exact_winners.append(uid)
        elif depth >= 1:
            # A depth with no tier in the table pays nothing rather than raising.
            if depth not in prizes:
                continue
            prize = int(ticket_price) * prizes[depth]
            consolation[uid] = consolation.get(uid, 0) + prize
            consolation_tickets.setdefault(uid, []).append((depth, prize))
            if uid not in tier_holder_seen[depth]:
                tier_holder_seen[depth].add(uid)
                tier_holders[depth].append(uid)

    rolldown_tier: int | str | None = None
    jackpot_winners: list[int] = list(exact_winners)

    if not exact_winners and must_win and participants:
        # Roll the pot down to the deepest tier that has holders…
        for d in range(exact_depth - 1, 0, -1):
            if tier_holders[d]:
                rolldown_tier = d
                jackpot_winners = list(tier_holders[d])
                break
        else:
            # …or, if nobody matched even one digit, split among everyone.
            rolldown_tier = "all"
            jackpot_winners = list(participants)

    return {
        "consolation": consolation,
        "consolation_tickets": consolation_tickets,
        "exact_winners": exact_winners,
        "jackpot_winners": jackpot_winners,
        "rolldown_tier": rolldown_tier,
        "tier_ticket_counts": tier_ticket_counts,
        "participants": participants,
    }
