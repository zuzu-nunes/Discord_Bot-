"""Pure helper logic for casino side-bet triggers and payouts."""


def evaluate_hole_card_bonus(c1: dict, c2: dict) -> int:
    """Returns the Hole Card Bonus multiplier for two hole cards (0 = no win)."""
    rank_order = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
    r1, r2 = c1['rank'], c2['rank']
    suited = c1['suit'] == c2['suit']
    # Normalize so r1 has the higher rank
    if rank_order.index(r1) < rank_order.index(r2):
        r1, r2 = r2, r1
    if r1 == r2:  # Pair
        if r1 == 'A':
            return 30
        if r1 in ('K', 'Q', 'J'):
            return 10
        return 3
    if suited:
        if r1 == 'A' and r2 == 'K':
            return 25
        if r1 == 'A' and r2 in ('Q', 'J'):
            return 20
        if r1 == 'K' and r2 == 'Q':
            return 10
        if r1 == 'K' and r2 == 'J':
            return 8
    else:
        if r1 == 'A' and r2 == 'K':
            return 5
        if r1 == 'A' and r2 in ('Q', 'J'):
            return 3
        if r1 == 'K' and r2 == 'Q':
            return 2
    return 0


def flop_qualifies_for_spin(flop: list[dict]) -> bool:
    """Returns True if the 3-card flop forms a Flush, Three-of-a-Kind, or Straight."""
    rank_order = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
    ranks = [c['rank'] for c in flop]
    suits = [c['suit'] for c in flop]
    if len(set(suits)) == 1:
        return True
    if len(set(ranks)) == 1:
        return True
    idxs = sorted(rank_order.index(r) for r in ranks)
    if idxs[2] - idxs[0] == 2 and len(set(idxs)) == 3:
        return True
    # Wheel straight: A-2-3
    if set(idxs) == {0, 1, 12}:
        return True
    return False


def hole_cards_are_pair(cards: list[dict]) -> bool:
    """Returns True if the two hole cards form a pocket pair."""
    return cards[0]['rank'] == cards[1]['rank']

