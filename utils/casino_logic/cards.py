"""Card formatting and scoring helpers for casino games."""


def calculate_bj_score(hand: list[dict]) -> int:
    """Calculate the best possible Blackjack score for a hand."""
    val = 0
    aces = 0
    for c in hand:
        if c['rank'] in ['J', 'Q', 'K']:
            val += 10
        elif c['rank'] == 'A':
            val += 11
            aces += 1
        else:
            val += int(c['rank'])

    while val > 21 and aces > 0:
        val -= 10
        aces -= 1
    return val


def format_hand(hand: list[dict], hidden: bool = False) -> str:
    """Format a list of card dicts into a readable string."""
    if hidden:
        return f"{hand[0]['rank']}{hand[0]['suit']} 🎴"
    return " ".join([f"{c['rank']}{c['suit']}" for c in hand])


def calculate_baccarat_score(hand: list[dict]) -> int:
    """Calculate baccarat hand value (0-9)."""
    total = 0
    for c in hand:
        if c['rank'] in ['J', 'Q', 'K', '10']:
            total += 0
        elif c['rank'] == 'A':
            total += 1
        else:
            total += int(c['rank'])
    return total % 10

