"""Pure poker-hand evaluation helpers for casino games."""

from collections import Counter


def evaluate_video_poker_hand(hand: list[dict]) -> str:
    """Evaluate a 5-card hand and return the Video Poker (Jacks or Better) rank string."""
    rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
    values = [rank_map[c['rank']] for c in hand]
    suits = [c['suit'] for c in hand]
    rank_counts = Counter(values)
    counts = sorted(rank_counts.values(), reverse=True)
    sorted_vals = sorted(values)

    is_flush = len(set(suits)) == 1
    is_straight = (sorted_vals[-1] - sorted_vals[0] == 4 and len(set(sorted_vals)) == 5)
    if sorted_vals == [2, 3, 4, 5, 14]:
        is_straight = True

    if is_flush and is_straight:
        if sorted_vals == [10, 11, 12, 13, 14]:
            return "royal_flush"
        return "straight_flush"
    if counts == [4, 1]:
        return "four_of_a_kind"
    if counts == [3, 2]:
        return "full_house"
    if is_flush:
        return "flush"
    if is_straight:
        return "straight"
    if counts == [3, 1, 1]:
        return "three_of_a_kind"
    if counts == [2, 2, 1]:
        return "two_pair"
    if counts == [2, 1, 1, 1]:
        pair_rank = next((rank for rank, count in rank_counts.items() if count == 2), 0)
        if pair_rank >= 11:
            return "jacks_or_better"
    return "loss"


def evaluate_holdem_hand(cards: list[dict]) -> tuple[str, int]:
    """Evaluate best 5-card poker hand from 5-7 cards. Returns (hand_rank_str, numeric_score)."""
    from itertools import combinations
    rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}

    def _kickers_score(vals):
        score = 0
        for i, v in enumerate(vals):
            score += v * (15 ** (4 - i))
        return score

    def _score_five(five):
        values = sorted([rank_map[c['rank']] for c in five], reverse=True)
        suits = [c['suit'] for c in five]
        counts = Counter(values)
        sorted_vals = sorted(values)
        is_flush = len(set(suits)) == 1
        is_straight = (sorted_vals[-1] - sorted_vals[0] == 4 and len(set(sorted_vals)) == 5)
        if sorted_vals == [2, 3, 4, 5, 14]:
            is_straight = True
            sorted_vals = [1, 2, 3, 4, 5]
            values = [5, 4, 3, 2, 1]

        freq = sorted(counts.items(), key=lambda x: (-x[1], -x[0]))
        BASE = 1_000_000

        if is_flush and is_straight:
            if sorted(values) == [10, 11, 12, 13, 14]:
                return ("royal_flush", 9 * BASE + max(sorted_vals))
            return ("straight_flush", 8 * BASE + max(sorted_vals))
        if freq[0][1] == 4:
            return ("four_of_a_kind", 7 * BASE + freq[0][0] * 15 + freq[1][0])
        if freq[0][1] == 3 and freq[1][1] == 2:
            return ("full_house", 6 * BASE + freq[0][0] * 15 + freq[1][0])
        if is_flush:
            return ("flush", 5 * BASE + _kickers_score(values))
        if is_straight:
            return ("straight", 4 * BASE + max(sorted_vals))
        if freq[0][1] == 3:
            kickers = sorted([f[0] for f in freq[1:]], reverse=True)
            return ("three_of_a_kind", 3 * BASE + freq[0][0] * 225 + kickers[0] * 15 + kickers[1])
        if freq[0][1] == 2 and freq[1][1] == 2:
            high_pair = max(freq[0][0], freq[1][0])
            low_pair = min(freq[0][0], freq[1][0])
            return ("two_pair", 2 * BASE + high_pair * 225 + low_pair * 15 + freq[2][0])
        if freq[0][1] == 2:
            kickers = sorted([f[0] for f in freq[1:]], reverse=True)
            return ("one_pair", 1 * BASE + freq[0][0] * (15 ** 3) + kickers[0] * (15 ** 2) + kickers[1] * 15 + kickers[2])
        return ("high_card", _kickers_score(values))

    best_name = "high_card"
    best_score = -1
    combos = list(combinations(cards, 5)) if len(cards) > 5 else [cards]
    for combo in combos:
        name, score = _score_five(list(combo))
        if score > best_score:
            best_score = score
            best_name = name
    return (best_name, best_score)


def evaluate_three_card_hand(cards: list[dict]) -> tuple[str, int]:
    """Evaluate a 3-card poker hand. Returns (hand_name, score) where higher score beats lower."""
    rank_order = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
    rank_vals = {r: i for i, r in enumerate(rank_order)}

    ranks = sorted([rank_vals[c['rank']] for c in cards], reverse=True)
    suits = [c['suit'] for c in cards]

    is_flush = len(set(suits)) == 1

    is_straight = False
    if ranks[0] - ranks[2] == 2 and len(set(ranks)) == 3:
        is_straight = True
    elif sorted(ranks) == [0, 1, 12]:
        is_straight = True
        ranks = [3, 2, 1]

    cnt = Counter(ranks)
    counts = sorted(cnt.values(), reverse=True)

    top = ranks[0]

    if is_straight and is_flush:
        return ('straight_flush', 6_000_000 + top)
    if counts[0] == 3:
        return ('three_of_a_kind', 5_000_000 + top)
    if is_straight:
        return ('straight', 4_000_000 + top)
    if is_flush:
        return ('flush', 3_000_000 + top)
    if counts[0] == 2:
        pair_rank = max(r for r, c in cnt.items() if c == 2)
        return ('pair', 2_000_000 + pair_rank)
    return ('high_card', top)


def evaluate_deuces_wild_hand(hand: list[dict]) -> str:
    """Evaluate a 5-card Deuces Wild hand. 2s are wild."""
    rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
    wilds = sum(1 for c in hand if c['rank'] == '2')
    naturals = [c for c in hand if c['rank'] != '2']
    nat_values = [rank_map[c['rank']] for c in naturals]
    nat_suits = [c['suit'] for c in naturals]

    if wilds == 4:
        return "four_deuces"

    nat_counts = Counter(nat_values)
    counts = sorted(nat_counts.values(), reverse=True) if nat_counts else []

    is_flush = len(set(nat_suits)) == 1 if naturals else False

    def can_make_straight(vals, wild_count):
        if not vals:
            return True
        for low in range(max(1, min(vals) - wild_count), 15):
            target = set(range(low, low + 5))
            if max(target) > 14:
                continue
            needed = len(target - set(vals))
            if needed <= wild_count:
                return True
        real_target = {14, 3, 4, 5}
        needed = len(real_target - set(vals))
        if needed <= wild_count:
            return True
        return False

    is_straight = can_make_straight(nat_values, wilds)

    max_kind = (counts[0] if counts else 0) + wilds

    if max_kind >= 5:
        if wilds == 0 and is_flush and sorted(nat_values) == [10, 11, 12, 13, 14]:
            return "natural_royal_flush"
        if is_flush and is_straight and (not nat_values or max(nat_values) >= 10):
            needed_royal = {10, 11, 12, 13, 14} - set(nat_values)
            if len(needed_royal) <= wilds and is_flush:
                return "wild_royal_flush"
        return "five_of_a_kind"

    if wilds == 0 and is_flush and sorted(nat_values) == [10, 11, 12, 13, 14]:
        return "natural_royal_flush"

    if is_flush and is_straight:
        needed_royal = {10, 11, 12, 13, 14} - set(nat_values)
        if len(needed_royal) <= wilds and is_flush:
            return "wild_royal_flush"
        return "straight_flush"

    if wilds == 4:
        return "four_deuces"

    if max_kind >= 4:
        return "four_of_a_kind"
    if max_kind >= 3 and len(nat_counts) <= 2:
        if counts and len(counts) >= 2 and counts[0] + counts[1] + wilds >= 5:
            return "full_house"
        if max_kind >= 3 and sum(counts) + wilds >= 5:
            return "full_house"
    if is_flush:
        return "flush"
    if is_straight:
        return "straight"
    if max_kind >= 3:
        return "three_of_a_kind"
    return "loss"


def evaluate_bonus_poker_hand(hand: list[dict]) -> str:
    """Evaluate a Bonus Poker hand — same as Jacks or Better but with bonus four-of-a-kind payouts."""
    rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
    values = [rank_map[c['rank']] for c in hand]
    suits = [c['suit'] for c in hand]
    rank_counts = Counter(values)
    counts = sorted(rank_counts.values(), reverse=True)
    sorted_vals = sorted(values)

    is_flush = len(set(suits)) == 1
    is_straight = (sorted_vals[-1] - sorted_vals[0] == 4 and len(set(sorted_vals)) == 5)
    if sorted_vals == [2, 3, 4, 5, 14]:
        is_straight = True

    if is_flush and is_straight:
        if sorted_vals == [10, 11, 12, 13, 14]:
            return "royal_flush"
        return "straight_flush"
    if counts == [4, 1]:
        quad_rank = next((rank for rank, count in rank_counts.items() if count == 4), 0)
        if quad_rank == 14:
            return "four_aces"
        if quad_rank in [2, 3, 4]:
            return "four_2_3_4"
        return "four_of_a_kind"
    if counts == [3, 2]:
        return "full_house"
    if is_flush:
        return "flush"
    if is_straight:
        return "straight"
    if counts == [3, 1, 1]:
        return "three_of_a_kind"
    if counts == [2, 2, 1]:
        return "two_pair"
    if counts == [2, 1, 1, 1]:
        pair_rank = next((rank for rank, count in rank_counts.items() if count == 2), 0)
        if pair_rank >= 11:
            return "jacks_or_better"
    return "loss"


def evaluate_paigow_low(hand: list[dict]) -> int:
    """Score a 2-card Pai Gow low hand. Higher is better. Pair > high cards."""
    rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
    vals = sorted([rank_map[c['rank']] for c in hand], reverse=True)
    if vals[0] == vals[1]:
        return 1000 + vals[0]
    return vals[0] * 15 + vals[1]


def set_paigow_house_way(cards: list[dict]) -> tuple[list[dict], list[dict]]:
    """Set 7 cards into (high_hand[5], low_hand[2]) using simplified house way."""
    from itertools import combinations
    rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}

    best_split = None
    best_score = (-1, -1)

    for low_indices in combinations(range(7), 2):
        low = [cards[i] for i in low_indices]
        high = [cards[i] for i in range(7) if i not in low_indices]

        high_name, high_score = evaluate_holdem_hand(high)
        low_score = evaluate_paigow_low(low)

        high_rank_ok = True
        if high_name == "high_card":
            low_vals = sorted([rank_map[c['rank']] for c in low], reverse=True)
            high_vals = sorted([rank_map[c['rank']] for c in high], reverse=True)
            if len(low_vals) == 2 and len(high_vals) >= 2:
                if high_vals[0] < low_vals[0]:
                    high_rank_ok = False
                elif high_vals[0] == low_vals[0] and high_vals[1] < low_vals[1]:
                    high_rank_ok = False

        if not high_rank_ok:
            continue

        score = (low_score, high_score)
        if score > best_score:
            best_score = score
            best_split = (high, low)

    if best_split is None:
        sorted_cards = sorted(cards, key=lambda c: rank_map[c['rank']])
        return sorted_cards[2:], sorted_cards[:2]

    return best_split

