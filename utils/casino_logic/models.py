"""Shared lightweight data models for casino game state."""


class TablePlayerState:
    """Tracks one player's state at the Xtreme Hold'em table."""

    __slots__ = (
        'member',
        'ante',
        'blind',
        'trips_bet',
        'spades_bet',
        'hcb_bet',
        'spin_bet',
        'hole_cards',
        'deduct_result',
        'play_bet',
        'bet_phase',
        'folded',
        '_hcb_mult',
        '_spin_triggered',
        'total_wagered',
        'show_tips',
        'blind_4x',
    )

    def __init__(self, member, ante, trips_bet, spades_bet, hcb_bet, spin_bet, deduct_result, show_tips: bool = False):
        self.member = member
        self.ante = ante
        self.blind = ante
        self.trips_bet = trips_bet
        self.spades_bet = spades_bet
        self.hcb_bet = hcb_bet
        self.spin_bet = spin_bet
        self.deduct_result = deduct_result
        self.hole_cards: list[dict] = []
        self.play_bet = 0
        self.bet_phase: str | None = None  # preflop / flop / river
        self.folded = False
        self._hcb_mult = 0
        self._spin_triggered = False
        self.total_wagered = ante * 2 + trips_bet + spades_bet + hcb_bet + spin_bet
        self.show_tips = show_tips
        self.blind_4x = False  # Commit to 4x play bet before seeing cards

    def reset_for_next_round(self, deduct_result):
        """Reset round-specific state for a continuing player."""
        self.deduct_result = deduct_result
        self.hole_cards = []
        self.play_bet = 0
        self.bet_phase = None
        self.folded = False
        self._hcb_mult = 0
        self._spin_triggered = False
        # blind_4x is NOT reset — preserved so continue lobby can show/toggle it
        self.total_wagered = self.ante * 2 + self.trips_bet + self.spades_bet + self.hcb_bet + self.spin_bet

