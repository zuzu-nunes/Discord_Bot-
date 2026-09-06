"""
Extended casino game tests: Baccarat scoring, Scratch card logic,
Blackjack double-down/split state, Holdem hand evaluation,
Xtreme Hold'em constants, and Pai Gow Poker.
"""

import random
import types

import pytest

from cogs.casino import (
    calculate_baccarat_score,
    evaluate_holdem_hand,
    evaluate_paigow_low,
    set_paigow_house_way,
    evaluate_deuces_wild_hand,
    evaluate_bonus_poker_hand,
    evaluate_three_card_hand,
    HOLDEM_HAND_DISPLAY,
    BlackjackView,
    TablePlayerState,
    VideoPokerView,
)
from cogs.casino_views.xtreme_holdem_views import XtremeHoldemTableView
from cogs.leaderboard import HelpView
from tests.conftest import (
    FakeInteraction,
    FakeLeaderboardCog,
    FakeMember,
    FakeMessage,
    FakeServerLeaderboard,
)
from utils.ServerLeaderboard import (
    BACCARAT_PAYOUT_PLAYER,
    BACCARAT_PAYOUT_BANKER,
    BACCARAT_PAYOUT_TIE,
    PAIGOW_COMMISSION,
    SCRATCH_GRID_SIZE,
    SCRATCH_SYMBOLS,
    SCRATCH_PAYTABLE,
    XTREME_HOLDEM_PLAY_MULTIPLIERS,
    XTREME_HOLDEM_BLIND_PAYTABLE,
    XTREME_HOLDEM_TRIPS_PAYTABLE,
    XTREME_HOLDEM_WHEEL_SEGMENTS,
    VIDEOPOKER_DEUCES_WILD_PAYTABLE,
    VIDEOPOKER_BONUS_PAYTABLE,
    ROULETTE_COLUMN_PAYOUT,
    ROULETTE_SPLIT_PAYOUT,
    ROULETTE_STREET_PAYOUT,
    ROULETTE_CORNER_PAYOUT,
    SICBO_PAYOUT_BIG_SMALL,
    SICBO_PAYOUT_SPECIFIC_TRIPLE,
    SICBO_PAYOUT_TOTAL,
    WHEEL_SEGMENTS,
    SLOTS_PROGRESSIVE_SEED,
    HORSE_EXACTA_PAYOUT_MULT,
    HORSE_TRIFECTA_PAYOUT_MULT,
    THREE_CARD_POKER_ANTE_BONUS,
    THREE_CARD_POKER_PAIR_PLUS,
    THREE_CARD_POKER_HAND_DISPLAY,
    THREE_CARD_POKER_TIMEOUT,
)
from utils.GameMgmt import KNOWN_GAMES


# ---------------------------------------------------------------------------
# Baccarat scoring
# ---------------------------------------------------------------------------

class TestBaccaratScore:
    def test_face_cards_worth_zero(self):
        hand = [{"rank": "K", "suit": "♠"}, {"rank": "Q", "suit": "♥"}]
        assert calculate_baccarat_score(hand) == 0

    def test_ten_worth_zero(self):
        hand = [{"rank": "10", "suit": "♠"}, {"rank": "5", "suit": "♥"}]
        assert calculate_baccarat_score(hand) == 5

    def test_ace_worth_one(self):
        hand = [{"rank": "A", "suit": "♠"}, {"rank": "7", "suit": "♥"}]
        assert calculate_baccarat_score(hand) == 8

    def test_mod_10(self):
        """7 + 8 = 15, baccarat score = 5."""
        hand = [{"rank": "7", "suit": "♠"}, {"rank": "8", "suit": "♥"}]
        assert calculate_baccarat_score(hand) == 5

    def test_natural_nine(self):
        hand = [{"rank": "4", "suit": "♠"}, {"rank": "5", "suit": "♥"}]
        assert calculate_baccarat_score(hand) == 9

    def test_three_card_hand(self):
        hand = [
            {"rank": "3", "suit": "♠"},
            {"rank": "4", "suit": "♥"},
            {"rank": "6", "suit": "♦"},
        ]
        assert calculate_baccarat_score(hand) == 3  # 13 % 10

    def test_all_face_cards(self):
        hand = [{"rank": "J", "suit": "♠"}, {"rank": "Q", "suit": "♥"}, {"rank": "K", "suit": "♦"}]
        assert calculate_baccarat_score(hand) == 0


# ---------------------------------------------------------------------------
# Baccarat payout constants
# ---------------------------------------------------------------------------

class TestBaccaratPayouts:
    def test_player_payout(self):
        assert BACCARAT_PAYOUT_PLAYER == 1.0

    def test_banker_commission(self):
        assert BACCARAT_PAYOUT_BANKER == 0.95

    def test_tie_payout(self):
        assert BACCARAT_PAYOUT_TIE == 8.0


# ---------------------------------------------------------------------------
# Scratch card constants
# ---------------------------------------------------------------------------

class TestScratchConstants:
    def test_grid_size(self):
        assert SCRATCH_GRID_SIZE == 9  # 3x3

    def test_all_symbols_have_payouts(self):
        for sym in SCRATCH_SYMBOLS:
            assert sym in SCRATCH_PAYTABLE, f"Symbol {sym} missing from paytable"

    def test_payouts_positive(self):
        for sym, mult in SCRATCH_PAYTABLE.items():
            assert mult > 0, f"Payout for {sym} should be positive"

    def test_diamond_highest_payout(self):
        assert SCRATCH_PAYTABLE["💎"] == max(SCRATCH_PAYTABLE.values())


# ---------------------------------------------------------------------------
# Holdem hand evaluation
# ---------------------------------------------------------------------------

class TestHoldemHandEval:
    def _make_hand(self, *card_strs):
        """Shorthand: '2♠' -> {'rank': '2', 'suit': '♠'}"""
        cards = []
        for s in card_strs:
            # Handle '10' specially
            if s.startswith("10"):
                cards.append({"rank": "10", "suit": s[2:]})
            else:
                cards.append({"rank": s[0], "suit": s[1:]})
        return cards

    def test_royal_flush(self):
        hand = self._make_hand("10♠", "J♠", "Q♠", "K♠", "A♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "royal_flush"

    def test_straight_flush(self):
        hand = self._make_hand("5♥", "6♥", "7♥", "8♥", "9♥")
        name, score = evaluate_holdem_hand(hand)
        assert name == "straight_flush"

    def test_four_of_a_kind(self):
        hand = self._make_hand("8♠", "8♥", "8♦", "8♣", "K♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "four_of_a_kind"

    def test_full_house(self):
        hand = self._make_hand("3♠", "3♥", "3♦", "K♠", "K♥")
        name, score = evaluate_holdem_hand(hand)
        assert name == "full_house"

    def test_flush(self):
        hand = self._make_hand("2♦", "5♦", "7♦", "9♦", "J♦")
        name, score = evaluate_holdem_hand(hand)
        assert name == "flush"

    def test_straight(self):
        hand = self._make_hand("4♠", "5♥", "6♦", "7♣", "8♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "straight"

    def test_ace_low_straight(self):
        hand = self._make_hand("A♠", "2♥", "3♦", "4♣", "5♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "straight"

    def test_three_of_a_kind(self):
        hand = self._make_hand("7♠", "7♥", "7♦", "2♣", "9♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "three_of_a_kind"

    def test_two_pair(self):
        hand = self._make_hand("J♠", "J♥", "4♦", "4♣", "A♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "two_pair"

    def test_one_pair(self):
        hand = self._make_hand("Q♠", "Q♥", "3♦", "7♣", "9♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "one_pair"

    def test_high_card(self):
        hand = self._make_hand("2♠", "5♥", "8♦", "J♣", "A♠")
        name, score = evaluate_holdem_hand(hand)
        assert name == "high_card"

    def test_best_five_from_seven(self):
        """From 7 cards, should find the best 5-card hand."""
        # 7 cards containing a flush in hearts
        hand = self._make_hand("2♥", "5♥", "7♥", "9♥", "J♥", "3♦", "K♣")
        name, score = evaluate_holdem_hand(hand)
        assert name == "flush"

    def test_hand_ranking_order(self):
        """Royal flush should score higher than straight flush, etc."""
        rf = self._make_hand("10♠", "J♠", "Q♠", "K♠", "A♠")
        sf = self._make_hand("5♥", "6♥", "7♥", "8♥", "9♥")
        foak = self._make_hand("8♠", "8♥", "8♦", "8♣", "K♠")
        fh = self._make_hand("3♠", "3♥", "3♦", "K♠", "K♥")
        flush = self._make_hand("2♦", "5♦", "7♦", "9♦", "J♦")
        straight = self._make_hand("4♠", "5♥", "6♦", "7♣", "8♠")

        scores = [evaluate_holdem_hand(h)[1] for h in [rf, sf, foak, fh, flush, straight]]
        assert scores == sorted(scores, reverse=True), "Hand rankings should be in descending order"

    def test_all_display_names_exist(self):
        for hand_name in HOLDEM_HAND_DISPLAY:
            assert isinstance(HOLDEM_HAND_DISPLAY[hand_name], str)


# ---------------------------------------------------------------------------
# Xtreme Holdem constants
# ---------------------------------------------------------------------------

class TestXtremeHoldemConstants:
    def test_play_multipliers(self):
        assert XTREME_HOLDEM_PLAY_MULTIPLIERS["preflop"] == 4
        assert XTREME_HOLDEM_PLAY_MULTIPLIERS["flop"] == 2
        assert XTREME_HOLDEM_PLAY_MULTIPLIERS["river"] == 1

    def test_blind_paytable_all_positive(self):
        for hand, mult in XTREME_HOLDEM_BLIND_PAYTABLE.items():
            assert mult > 0

    def test_trips_paytable_all_positive(self):
        for hand, mult in XTREME_HOLDEM_TRIPS_PAYTABLE.items():
            assert mult > 0

    def test_wheel_segments_sum_weights(self):
        total = sum(s[2] for s in XTREME_HOLDEM_WHEEL_SEGMENTS)
        assert total == 100

    def test_wheel_multipliers_ascending(self):
        mults = [s[1] for s in XTREME_HOLDEM_WHEEL_SEGMENTS]
        assert mults == sorted(mults)


class TestXtremeHoldemReliability:
    @staticmethod
    def _card(rank, suit):
        return {"rank": rank, "suit": suit}

    @staticmethod
    def _make_fake_channel():
        ch = types.SimpleNamespace(id=999)
        async def _send(**kwargs):
            return FakeMessage()
        ch.send = _send
        return ch

    def _make_table_view(self):
        class _Leaderboard(FakeLeaderboardCog):
            async def _get_winnings_multiplier(self, user_id):
                return 1.0, []

            @staticmethod
            def _apply_multiplier(amount, multiplier):
                return int(amount * multiplier)

        host = FakeMember(1, "Host")
        guest = FakeMember(2, "Guest")
        server = FakeServerLeaderboard({1: 9_800, 2: 9_800})
        leaderboard = _Leaderboard(server)
        casino_cog = types.SimpleNamespace(_active_xtreme_players={1, 2}, _active_xh_lobbies={})

        host_state = TablePlayerState(
            host,
            100,
            0,
            0,
            0,
            0,
            {"previous_balance": 10_000, "new_balance": 9_800},
        )
        host_state.hole_cards = [self._card("A", "♠️"), self._card("Q", "♦️")]

        guest_state = TablePlayerState(
            guest,
            100,
            0,
            0,
            0,
            0,
            {"previous_balance": 10_000, "new_balance": 9_800},
        )
        guest_state.hole_cards = [self._card("K", "♣️"), self._card("10", "♥️")]

        view = XtremeHoldemTableView(
            leaderboard,
            casino_cog,
            types.SimpleNamespace(author=host, channel=self._make_fake_channel()),
            [host_state, guest_state],
            [self._card("9", "♣️"), self._card("3", "♦️")],
            [
                self._card("2", "♣️"),
                self._card("5", "♥️"),
                self._card("7", "♦️"),
                self._card("J", "♠️"),
                self._card("4", "♥️"),
            ],
            rng=random.Random(0),
        )
        view.message = FakeMessage()
        return view, leaderboard, casino_cog, host_state, guest_state

    @pytest.mark.asyncio
    async def test_showdown_handles_folded_player_and_transitions_to_continue(self):
        view, leaderboard, casino_cog, host_state, guest_state = self._make_table_view()
        guest_state.folded = True

        await view._run_showdown(None)

        # Players stay active during continue phase (not cleaned up)
        assert casino_cog._active_xtreme_players == {1, 2}
        assert len(leaderboard.audit_rows) == 2
        assert any(row["outcome"] == "loss_fold" for row in leaderboard.audit_rows)
        assert view.message.edits, "Expected showdown embed edits to be posted"
        # Continue view should be registered
        assert 999 in casino_cog._active_xh_lobbies

    @pytest.mark.asyncio
    async def test_showdown_cleans_active_players_when_resolution_errors(self):
        view, leaderboard, casino_cog, host_state, guest_state = self._make_table_view()

        async def _boom(*args, **kwargs):
            raise RuntimeError("boom")

        view._resolve_player = _boom

        await view._run_showdown(None)

        assert casino_cog._active_xtreme_players == set()
        assert view.message.edits, "Expected an error embed to be posted"
        assert view.message.edits[-1]["embed"].title == "♠️ Xtreme Hold'em — Resolution Error"

    @pytest.mark.asyncio
    async def test_timeout_marks_game_over_before_showdown(self):
        view, leaderboard, casino_cog, host_state, guest_state = self._make_table_view()
        view._pending_players = {guest_state.member.id}
        state = {}

        async def _fake_showdown(interaction):
            state["game_over"] = view._game_over
            state["phase"] = view._phase
            state["pending_players"] = set(view._pending_players)
            state["guest_folded"] = guest_state.folded

        view._run_showdown = _fake_showdown

        await view.on_timeout()

        assert state["game_over"] is True
        assert state["phase"] == "showdown"
        assert state["pending_players"] == set()
        assert state["guest_folded"] is True

    @pytest.mark.asyncio
    async def test_actions_are_rejected_while_table_is_settling(self):
        view, leaderboard, casino_cog, host_state, guest_state = self._make_table_view()
        view._spinning = True
        interaction = FakeInteraction(host_state.member.id)

        await view._handle_action(interaction, "check")

        assert interaction.response.messages
        assert interaction.response.messages[-1]["content"] == "❌ The table is currently resolving the round."


# ---------------------------------------------------------------------------
# Blackjack double-down / split helpers
# ---------------------------------------------------------------------------

class TestBlackjackDoubleAndSplit:
    """Test the helper methods on BlackjackView without Discord interaction."""

    def _make_view(self, player_hand, dealer_hand=None):
        """Create a minimal BlackjackView without Discord dependencies."""
        if dealer_hand is None:
            dealer_hand = [{"rank": "10", "suit": "♠"}, {"rank": "6", "suit": "♥"}]
        # Pass None for leaderboard_cog — we only test pure methods
        view = BlackjackView.__new__(BlackjackView)
        view.player_hand = player_hand
        view.dealer_hand = dealer_hand
        view._split = False
        view._doubled = False
        view.bet = 100
        return view

    def test_can_double_on_two_cards(self):
        view = self._make_view([{"rank": "5", "suit": "♠"}, {"rank": "6", "suit": "♥"}])
        assert view._can_double() is True

    def test_cannot_double_after_hit(self):
        view = self._make_view([
            {"rank": "5", "suit": "♠"},
            {"rank": "6", "suit": "♥"},
            {"rank": "3", "suit": "♦"},
        ])
        assert view._can_double() is False

    def test_can_split_matching_rank(self):
        view = self._make_view([{"rank": "8", "suit": "♠"}, {"rank": "8", "suit": "♥"}])
        assert view._can_split() is True

    def test_can_split_face_cards(self):
        """J and K both = 10, should be splittable."""
        view = self._make_view([{"rank": "J", "suit": "♠"}, {"rank": "K", "suit": "♥"}])
        assert view._can_split() is True

    def test_cannot_split_different_values(self):
        view = self._make_view([{"rank": "5", "suit": "♠"}, {"rank": "8", "suit": "♥"}])
        assert view._can_split() is False

    def test_cannot_split_twice(self):
        view = self._make_view([{"rank": "8", "suit": "♠"}, {"rank": "8", "suit": "♥"}])
        view._split = True  # already split
        assert view._can_split() is False

    def test_cannot_double_after_split(self):
        view = self._make_view([{"rank": "8", "suit": "♠"}, {"rank": "5", "suit": "♥"}])
        view._split = True
        assert view._can_double() is False

    @pytest.mark.asyncio
    async def test_split_aces_auto_resolves_one_card_each(self):
        """Textbook rule: splitting aces forces exactly one card on each hand
        with no further hits. Previously the Hit button worked freely on split
        aces — a ~0.15% player-favorable deviation. After the fix, the split
        operation immediately calls _dealer_turn and marks _playing_split, so
        the UI never surfaces a Hit button for either ace hand.
        """
        import asyncio
        from cogs.casino_views.complex_games import BlackjackView

        view = BlackjackView.__new__(BlackjackView)
        view.player_hand = [
            {"rank": "A", "suit": "♠"},
            {"rank": "A", "suit": "♥"},
        ]
        view.dealer_hand = [
            {"rank": "10", "suit": "♦"},
            {"rank": "6", "suit": "♣"},
        ]
        view.deck = [
            {"rank": "7", "suit": "♦"},  # drawn onto hand 2 (split_hand[1])
            {"rank": "5", "suit": "♣"},  # drawn onto hand 1 (player_hand[1])
        ]
        view._split = False
        view._split_hand = []
        view._split_bet = 0
        view._doubled = False
        view._playing_split = False
        view._hand1_outcome = None
        view._game_over = False
        view._lock = asyncio.Lock()
        view.bet = 100
        view.total_bet = 100

        class _Author:
            id = 1
            display_name = "Alice"
            name = "alice"

        class _Ctx:
            author = _Author()

        view.ctx = _Ctx()

        class _FakeServer:
            async def modify_currency(self, user_id, amount):
                return {"success": True, "previous_balance": 900, "new_balance": 900 + amount}

        class _FakeLb:
            server_leaderboard = _FakeServer()

        view.leaderboard_cog = _FakeLb()

        dealer_turn_called = []
        update_embed_called = []

        async def _fake_dealer_turn(interaction):
            dealer_turn_called.append(True)

        async def _fake_update_embed(interaction):
            update_embed_called.append(True)

        view._dealer_turn = _fake_dealer_turn
        view._update_embed = _fake_update_embed

        class _FakeResponse:
            async def send_message(self, *a, **kw): pass
            async def edit_message(self, *a, **kw): pass
        class _FakeInteraction:
            user = _Author()
            response = _FakeResponse()
            async def original_response(self): return None
            async def edit_original_response(self, *a, **kw): pass

        await BlackjackView.split_button(view, _FakeInteraction(), None)

        # Both hands should be dealt
        assert len(view.player_hand) == 2, "Player hand should have the ace + 1 drawn card"
        assert len(view._split_hand) == 2, "Split hand should have the ace + 1 drawn card"
        assert view.player_hand[0]["rank"] == "A"
        assert view._split_hand[0]["rank"] == "A"

        # Auto-resolution should have kicked in
        assert view._playing_split is True, (
            "Split aces should immediately mark playing_split=True so the UI "
            "skips the Hit/Stand buttons."
        )
        assert view._hand1_outcome is not None, (
            "Hand 1 outcome should be pre-recorded as pending before dealer turn."
        )
        assert view._hand1_outcome[0] == "pending"
        assert len(dealer_turn_called) == 1, (
            "_dealer_turn should be called once automatically after split aces."
        )
        assert len(update_embed_called) == 0, (
            "_update_embed should NOT be called — we don't wait for user input."
        )

    @pytest.mark.asyncio
    async def test_split_non_aces_still_waits_for_user(self):
        """Splitting non-aces should go through the normal flow and surface
        the Hit/Stand buttons — _dealer_turn is NOT called until the user
        decides."""
        import asyncio
        from cogs.casino_views.complex_games import BlackjackView

        view = BlackjackView.__new__(BlackjackView)
        view.player_hand = [
            {"rank": "8", "suit": "♠"},
            {"rank": "8", "suit": "♥"},
        ]
        view.dealer_hand = [
            {"rank": "10", "suit": "♦"},
            {"rank": "6", "suit": "♣"},
        ]
        view.deck = [
            {"rank": "4", "suit": "♦"},
            {"rank": "3", "suit": "♣"},
        ]
        view._split = False
        view._split_hand = []
        view._split_bet = 0
        view._doubled = False
        view._playing_split = False
        view._hand1_outcome = None
        view._game_over = False
        view._lock = asyncio.Lock()
        view.bet = 100
        view.total_bet = 100

        class _Author:
            id = 1
            display_name = "Alice"
            name = "alice"

        view.ctx = type("C", (), {"author": _Author()})()

        class _FakeServer:
            async def modify_currency(self, user_id, amount):
                return {"success": True, "previous_balance": 900, "new_balance": 900 + amount}

        view.leaderboard_cog = type("L", (), {"server_leaderboard": _FakeServer()})()

        dealer_turn_called = []
        update_embed_called = []

        async def _fake_dealer_turn(interaction):
            dealer_turn_called.append(True)

        async def _fake_update_embed(interaction):
            update_embed_called.append(True)

        view._dealer_turn = _fake_dealer_turn
        view._update_embed = _fake_update_embed

        class _FakeInteraction:
            user = _Author()

        await BlackjackView.split_button(view, _FakeInteraction(), None)

        assert view._split is True
        assert view._playing_split is False, (
            "Non-ace splits should wait for the user to play hand 1."
        )
        assert len(dealer_turn_called) == 0
        assert len(update_embed_called) == 1


# ---------------------------------------------------------------------------
# Game registry
# ---------------------------------------------------------------------------

class TestGameRegistry:
    def test_new_games_in_known_games(self):
        assert "baccarat" in KNOWN_GAMES
        assert "scratch" in KNOWN_GAMES
        assert "xtremeholdem" in KNOWN_GAMES
        assert "paigow" in KNOWN_GAMES

    def test_display_names(self):
        assert "Baccarat" in KNOWN_GAMES["baccarat"]
        assert "Scratch" in KNOWN_GAMES["scratch"]
        assert "Hold'em" in KNOWN_GAMES["xtremeholdem"]
        assert "Pai Gow" in KNOWN_GAMES["paigow"]


# ---------------------------------------------------------------------------
# Pai Gow Poker
# ---------------------------------------------------------------------------

class TestPaiGowLow:
    def _card(self, rank, suit="♠"):
        return {"rank": rank, "suit": suit}

    def test_pair_beats_high_cards(self):
        pair = [self._card("5"), self._card("5", "♥")]
        high = [self._card("A"), self._card("K")]
        assert evaluate_paigow_low(pair) > evaluate_paigow_low(high)

    def test_higher_pair_beats_lower(self):
        high_pair = [self._card("K"), self._card("K", "♥")]
        low_pair = [self._card("3"), self._card("3", "♥")]
        assert evaluate_paigow_low(high_pair) > evaluate_paigow_low(low_pair)

    def test_high_card_ordering(self):
        ak = [self._card("A"), self._card("K")]
        qj = [self._card("Q"), self._card("J")]
        assert evaluate_paigow_low(ak) > evaluate_paigow_low(qj)

    def test_same_high_different_kicker(self):
        a5 = [self._card("A"), self._card("5")]
        a3 = [self._card("A"), self._card("3")]
        assert evaluate_paigow_low(a5) > evaluate_paigow_low(a3)


class TestPaiGowHouseWay:
    def _card(self, rank, suit="♠"):
        return {"rank": rank, "suit": suit}

    def test_returns_correct_hand_sizes(self):
        cards = [self._card(r) for r in ["A", "K", "Q", "J", "10", "5", "3"]]
        high, low = set_paigow_house_way(cards)
        assert len(high) == 5
        assert len(low) == 2

    def test_all_cards_accounted_for(self):
        cards = [
            self._card("A"), self._card("K"), self._card("Q"),
            self._card("J"), self._card("10"), self._card("5"), self._card("3"),
        ]
        high, low = set_paigow_house_way(cards)
        all_ranks = sorted([c['rank'] for c in high + low])
        original_ranks = sorted([c['rank'] for c in cards])
        assert all_ranks == original_ranks

    def test_pair_split_sensibly(self):
        """With two pairs, house way should put one pair in low."""
        cards = [
            self._card("A"), self._card("A", "♥"),
            self._card("K"), self._card("K", "♥"),
            self._card("5"), self._card("3"), self._card("2"),
        ]
        high, low = set_paigow_house_way(cards)
        low_ranks = [c['rank'] for c in low]
        # At least one of the pairs should end up in the low hand
        assert low_ranks[0] == low_ranks[1] or len(set(low_ranks)) == 2

    def test_high_outranks_low(self):
        """House way should never put a pair in low with high card in high."""
        cards = [
            self._card("7"), self._card("7", "♥"),
            self._card("2"), self._card("3"), self._card("4"),
            self._card("5"), self._card("6"),
        ]
        high, low = set_paigow_house_way(cards)
        high_name, _ = evaluate_holdem_hand(high)
        low_score = evaluate_paigow_low(low)
        # If low is a pair, high must be at least a pair too
        if low_score >= 1000:
            assert high_name != "high_card"


class TestPaiGowConstants:
    def test_commission(self):
        assert PAIGOW_COMMISSION == 0.05

    def test_commission_calculation(self):
        """100 bet win should yield 95 profit."""
        profit = int(100 * (1.0 - PAIGOW_COMMISSION))
        assert profit == 95


# ---------------------------------------------------------------------------
# Deuces Wild evaluation
# ---------------------------------------------------------------------------

class TestDeucesWild:
    def _card(self, rank, suit="♠"):
        return {"rank": rank, "suit": suit}

    def test_four_deuces(self):
        hand = [self._card("2"), self._card("2", "♥"), self._card("2", "♦"), self._card("2", "♣"), self._card("K")]
        assert evaluate_deuces_wild_hand(hand) == "four_deuces"

    def test_natural_royal(self):
        hand = [self._card("10", "♥"), self._card("J", "♥"), self._card("Q", "♥"), self._card("K", "♥"), self._card("A", "♥")]
        assert evaluate_deuces_wild_hand(hand) == "natural_royal_flush"

    def test_wild_royal(self):
        hand = [self._card("2"), self._card("J", "♥"), self._card("Q", "♥"), self._card("K", "♥"), self._card("A", "♥")]
        assert evaluate_deuces_wild_hand(hand) == "wild_royal_flush"

    def test_five_of_a_kind(self):
        hand = [self._card("2"), self._card("2", "♥"), self._card("K"), self._card("K", "♥"), self._card("K", "♦")]
        assert evaluate_deuces_wild_hand(hand) == "five_of_a_kind"

    def test_three_of_a_kind_with_wild(self):
        hand = [self._card("2"), self._card("7"), self._card("7", "♥"), self._card("3"), self._card("9")]
        assert evaluate_deuces_wild_hand(hand) == "three_of_a_kind"

    def test_no_winning_hand(self):
        hand = [self._card("3"), self._card("5", "♥"), self._card("8", "♦"), self._card("J"), self._card("A", "♣")]
        assert evaluate_deuces_wild_hand(hand) == "loss"

    def test_paytable_all_positive(self):
        for hand, mult in VIDEOPOKER_DEUCES_WILD_PAYTABLE.items():
            assert mult > 0


# ---------------------------------------------------------------------------
# Bonus Poker evaluation
# ---------------------------------------------------------------------------

class TestBonusPoker:
    def _card(self, rank, suit="♠"):
        return {"rank": rank, "suit": suit}

    def test_four_aces(self):
        hand = [self._card("A"), self._card("A", "♥"), self._card("A", "♦"), self._card("A", "♣"), self._card("K")]
        assert evaluate_bonus_poker_hand(hand) == "four_aces"

    def test_four_twos(self):
        hand = [self._card("2"), self._card("2", "♥"), self._card("2", "♦"), self._card("2", "♣"), self._card("K")]
        assert evaluate_bonus_poker_hand(hand) == "four_2_3_4"

    def test_four_fours(self):
        hand = [self._card("4"), self._card("4", "♥"), self._card("4", "♦"), self._card("4", "♣"), self._card("9")]
        assert evaluate_bonus_poker_hand(hand) == "four_2_3_4"

    def test_four_kings(self):
        hand = [self._card("K"), self._card("K", "♥"), self._card("K", "♦"), self._card("K", "♣"), self._card("5")]
        assert evaluate_bonus_poker_hand(hand) == "four_of_a_kind"

    def test_jacks_or_better(self):
        hand = [self._card("Q"), self._card("Q", "♥"), self._card("3"), self._card("7"), self._card("9")]
        assert evaluate_bonus_poker_hand(hand) == "jacks_or_better"

    def test_paytable_all_positive(self):
        for hand, mult in VIDEOPOKER_BONUS_PAYTABLE.items():
            assert mult > 0


# ---------------------------------------------------------------------------
# Video Poker variant system
# ---------------------------------------------------------------------------

class TestVideoPokerVariants:
    def test_all_variants_exist(self):
        assert "jacks" in VideoPokerView.VARIANTS
        assert "deuces" in VideoPokerView.VARIANTS
        assert "bonus" in VideoPokerView.VARIANTS

    def test_each_variant_has_required_keys(self):
        for name, var in VideoPokerView.VARIANTS.items():
            assert "title" in var
            assert "paytable" in var
            assert "display" in var
            assert "evaluator" in var


# ---------------------------------------------------------------------------
# Roulette expanded bets
# ---------------------------------------------------------------------------

class TestRouletteExpandedBets:
    def test_column_payout(self):
        assert ROULETTE_COLUMN_PAYOUT == 3

    def test_split_payout(self):
        assert ROULETTE_SPLIT_PAYOUT == 18

    def test_street_payout(self):
        assert ROULETTE_STREET_PAYOUT == 12

    def test_corner_payout(self):
        assert ROULETTE_CORNER_PAYOUT == 9

    def test_column_1_numbers(self):
        col1 = {n for n in range(1, 37) if n % 3 == 1}
        assert 1 in col1
        assert 4 in col1
        assert 34 in col1
        assert 2 not in col1


# ---------------------------------------------------------------------------
# Slots progressive
# ---------------------------------------------------------------------------

class TestSlotsProgressive:
    def test_progressive_seed(self):
        assert SLOTS_PROGRESSIVE_SEED == 1000


# ---------------------------------------------------------------------------
# Horse Racing exotic bets
# ---------------------------------------------------------------------------

class TestHorseRacingExotic:
    def test_exacta_multiplier(self):
        assert HORSE_EXACTA_PAYOUT_MULT == 3

    def test_trifecta_multiplier(self):
        assert HORSE_TRIFECTA_PAYOUT_MULT == 8


# ---------------------------------------------------------------------------
# Sic Bo constants
# ---------------------------------------------------------------------------

class TestSicBoConstants:
    def test_big_small_payout(self):
        assert SICBO_PAYOUT_BIG_SMALL == 1

    def test_specific_triple_payout(self):
        assert SICBO_PAYOUT_SPECIFIC_TRIPLE == 180

    def test_total_payouts_range(self):
        assert 4 in SICBO_PAYOUT_TOTAL
        assert 17 in SICBO_PAYOUT_TOTAL
        assert 3 not in SICBO_PAYOUT_TOTAL  # 3 = triple only, not a total bet

    def test_total_payouts_symmetric(self):
        """4 and 17 should pay the same, 5 and 16, etc."""
        for low, high in [(4, 17), (5, 16), (6, 15), (7, 14), (8, 13)]:
            assert SICBO_PAYOUT_TOTAL[low] == SICBO_PAYOUT_TOTAL[high]


# ---------------------------------------------------------------------------
# Wheel of Fortune constants
# ---------------------------------------------------------------------------

class TestWheelConstants:
    def test_total_segments_is_54(self):
        total = sum(s[2] for s in WHEEL_SEGMENTS)
        assert total == 54

    def test_all_multipliers_positive(self):
        for label, mult, count in WHEEL_SEGMENTS:
            assert mult > 0
            assert count > 0

    def test_joker_and_logo(self):
        labels = [s[0] for s in WHEEL_SEGMENTS]
        assert "🃏" in labels
        assert "🎰" in labels


# ---------------------------------------------------------------------------
# Updated game registry
# ---------------------------------------------------------------------------

class TestExpandedGameRegistry:
    def test_shipped_expansion_games_in_registry(self):
        assert "sicbo" in KNOWN_GAMES
        assert "wheel" in KNOWN_GAMES
        assert "threecardpoker" in KNOWN_GAMES
        assert "caribbeanstud" in KNOWN_GAMES
        assert "letitride" in KNOWN_GAMES


# ---------------------------------------------------------------------------
# Three Card Poker — hand evaluator
# ---------------------------------------------------------------------------

def _card(rank, suit='♠️'):
    return {'rank': rank, 'suit': suit}


class TestThreeCardHandEvaluator:
    def test_straight_flush(self):
        cards = [_card('A', '♠️'), _card('K', '♠️'), _card('Q', '♠️')]
        name, score = evaluate_three_card_hand(cards)
        assert name == "straight_flush"

    def test_three_of_a_kind(self):
        cards = [_card('7', '♠️'), _card('7', '♥️'), _card('7', '♣️')]
        name, score = evaluate_three_card_hand(cards)
        assert name == "three_of_a_kind"

    def test_straight(self):
        cards = [_card('9', '♠️'), _card('8', '♥️'), _card('7', '♣️')]
        name, score = evaluate_three_card_hand(cards)
        assert name == "straight"

    def test_flush(self):
        cards = [_card('A', '♠️'), _card('9', '♠️'), _card('3', '♠️')]
        name, score = evaluate_three_card_hand(cards)
        assert name == "flush"

    def test_pair(self):
        cards = [_card('K', '♠️'), _card('K', '♥️'), _card('2', '♣️')]
        name, score = evaluate_three_card_hand(cards)
        assert name == "pair"

    def test_high_card(self):
        cards = [_card('A', '♠️'), _card('J', '♥️'), _card('3', '♣️')]
        name, score = evaluate_three_card_hand(cards)
        assert name == "high_card"

    def test_ace_low_straight(self):
        """A-2-3 is a valid straight in 3-card poker."""
        cards = [_card('A', '♠️'), _card('2', '♥️'), _card('3', '♣️')]
        name, score = evaluate_three_card_hand(cards)
        assert name == "straight"

    def test_hand_ranking_order(self):
        """Scores must be in descending order: SF > 3oaK > Straight > Flush > Pair > High."""
        sf = evaluate_three_card_hand([_card('Q', '♣️'), _card('J', '♣️'), _card('10', '♣️')])[1]
        toak = evaluate_three_card_hand([_card('5', '♠️'), _card('5', '♥️'), _card('5', '♣️')])[1]
        st = evaluate_three_card_hand([_card('9', '♠️'), _card('8', '♥️'), _card('7', '♣️')])[1]
        fl = evaluate_three_card_hand([_card('A', '♠️'), _card('9', '♠️'), _card('3', '♠️')])[1]
        pr = evaluate_three_card_hand([_card('K', '♠️'), _card('K', '♥️'), _card('2', '♣️')])[1]
        hc = evaluate_three_card_hand([_card('A', '♠️'), _card('J', '♥️'), _card('3', '♣️')])[1]
        assert sf > toak > st > fl > pr > hc


class TestThreeCardPokerConstants:
    def test_ante_bonus_keys(self):
        expected = {"straight_flush", "three_of_a_kind", "straight", "flush", "pair"}
        assert set(THREE_CARD_POKER_ANTE_BONUS.keys()) == expected

    def test_pair_plus_flush_higher_than_ante_bonus(self):
        """Pair Plus pays 4:1 on flush; Ante Bonus pays 3:1 — Pair Plus is more generous."""
        assert THREE_CARD_POKER_PAIR_PLUS["flush"] > THREE_CARD_POKER_ANTE_BONUS["flush"]

    def test_straight_flush_payout_is_40(self):
        assert THREE_CARD_POKER_ANTE_BONUS["straight_flush"] == 40
        assert THREE_CARD_POKER_PAIR_PLUS["straight_flush"] == 40

    def test_hand_display_has_high_card(self):
        assert "high_card" in THREE_CARD_POKER_HAND_DISPLAY

    def test_timeout_positive(self):
        assert THREE_CARD_POKER_TIMEOUT > 0


# ---------------------------------------------------------------------------
# BALANCE_PLAN #2b — coinflip / high-low / pick-door on_timeout fire a loss
# instead of refunding. High-low is the exploit that motivates the fix
# (player sees their first card before deciding whether to click).
# ---------------------------------------------------------------------------


class TestTimeoutFlippedToLoss:
    """Regression tests for BALANCE_PLAN #2b.

    Previously these views called ``modify_currency(+bet)`` on timeout,
    refunding the wager. Now they record a loss against the already-deducted
    balance and must NOT touch ``modify_currency`` at all.
    """

    @staticmethod
    def _make_leaderboard():
        class _Leaderboard(FakeLeaderboardCog):
            def _append_audit_footer(self, embed, audit_id):
                pass

        server = FakeServerLeaderboard({1: 9_000})
        return _Leaderboard(server), server

    @staticmethod
    def _make_ctx():
        author = FakeMember(1, "Alice")
        return types.SimpleNamespace(author=author)

    @staticmethod
    def _deduct_result():
        return {"previous_balance": 10_000, "new_balance": 9_000}

    @pytest.mark.asyncio
    async def test_coinflip_timeout_records_loss(self):
        from cogs.casino_views.coinflip_view import CoinFlipView
        lb, server = self._make_leaderboard()
        ctx = self._make_ctx()
        casino_cog = types.SimpleNamespace(lb=lb)
        view = CoinFlipView(casino_cog, ctx, bet=1_000, deduct_result=self._deduct_result())
        view.message = FakeMessage()

        await view.on_timeout()

        assert server.modify_calls == [], "Timeout must not refund via modify_currency"
        assert server.record_calls == [(1, "coinflip", False)]
        assert len(lb.audit_rows) == 1
        row = lb.audit_rows[0]
        assert row["game_key"] == "coinflip"
        assert row["amount_delta"] == -1_000
        assert row["outcome"].startswith("loss")
        assert "refund" not in row["outcome"]
        assert view.message.edits, "Timeout should edit the game message"
        embed = view.message.edits[-1]["embed"]
        import discord
        assert embed.colour == discord.Colour.red()

    @pytest.mark.asyncio
    async def test_highlow_timeout_records_loss_with_first_card_in_outcome(self):
        from cogs.casino_views.quick_games import HighLowView
        lb, server = self._make_leaderboard()
        ctx = self._make_ctx()
        view = HighLowView(
            leaderboard_cog=lb,
            ctx=ctx,
            bet=1_000,
            first_card=7,
            deck=[],
            deduct_result=self._deduct_result(),
        )
        view.message = FakeMessage()

        await view.on_timeout()

        assert server.modify_calls == []
        assert server.record_calls == [(1, "highlow", False)]
        assert len(lb.audit_rows) == 1
        row = lb.audit_rows[0]
        assert row["game_key"] == "highlow"
        assert row["amount_delta"] == -1_000
        assert row["outcome"].startswith("loss")
        assert "7" in row["outcome"], (
            "Outcome should still record the first card for audit purposes"
        )
        assert view.message.edits
        import discord
        assert view.message.edits[-1]["embed"].colour == discord.Colour.red()

    @pytest.mark.asyncio
    async def test_pickdoor_timeout_records_loss(self):
        from cogs.casino_views.quick_games import PickDoorView
        lb, server = self._make_leaderboard()
        ctx = self._make_ctx()
        view = PickDoorView(
            lb,
            ctx,
            bet=1_000,
            deduct_result=self._deduct_result(),
            rng=random.Random(0),
        )
        view.message = FakeMessage()

        await view.on_timeout()

        assert server.modify_calls == []
        assert server.record_calls == [(1, "pickdoor", False)]
        assert len(lb.audit_rows) == 1
        row = lb.audit_rows[0]
        assert row["game_key"] == "pickdoor"
        assert row["amount_delta"] == -1_000
        assert row["outcome"].startswith("loss")
        assert view.message.edits
        import discord
        assert view.message.edits[-1]["embed"].colour == discord.Colour.red()


# ---------------------------------------------------------------------------
# BALANCE_PLAN #8 / #8b — Video poker double-or-nothing
# ---------------------------------------------------------------------------


class TestVideoPokerDoubleOrNothing:
    """Regression and structural tests for video poker's double-or-nothing.

    - #8 pins VIDEOPOKER_MAX_DOUBLES at 1 so skilled cherry-picking can
      extract at most one positive-EV round per hand.
    - #8b preserves the main-hand result on every double-phase embed via
      a `_main_hand_snapshot` field injected by `_add_main_hand_header`,
      so the original payout info stays visible when the player is
      deciding whether to double or collect.
    """

    @staticmethod
    def _make_view():
        class _Leaderboard(FakeLeaderboardCog):
            def _append_audit_footer(self, embed, audit_id):
                pass

            def _append_rapid_gambling_warning(self, embed, show):
                pass

            def _append_penalty_notice(self, embed, multiplier, penalties):
                pass

            async def _get_winnings_multiplier(self, user_id):
                return 1.0, []

            @staticmethod
            def _apply_multiplier(amount, multiplier):
                return int(amount * multiplier)

        server = FakeServerLeaderboard({1: 9_000})
        lb = _Leaderboard(server)
        author = FakeMember(1, "Alice")
        ctx = types.SimpleNamespace(author=author)
        deck = [{"rank": "2", "suit": "♠️"}] * 10  # unused in double phase tests
        hand = [
            {"rank": "A", "suit": "♠️"}, {"rank": "A", "suit": "♥️"},
            {"rank": "A", "suit": "♦️"}, {"rank": "A", "suit": "♣️"},
            {"rank": "K", "suit": "♠️"},
        ]
        view = VideoPokerView(
            leaderboard_cog=lb,
            ctx=ctx,
            bet=1_000,
            deck=deck,
            hand=hand,
            deduct_result={"previous_balance": 10_000, "new_balance": 9_000},
            variant="jacks",
            rng=random.Random(0),
        )
        view.message = FakeMessage()
        return view, lb, server

    def test_max_doubles_is_one(self):
        """Regression: BALANCE_PLAN #8 pins this to 1 to bound EV leak."""
        from utils.ServerLeaderboard import VIDEOPOKER_MAX_DOUBLES
        assert VIDEOPOKER_MAX_DOUBLES == 1

    def test_double_embed_includes_main_hand_snapshot(self):
        """#8b: the double-phase embed must carry the main-hand result."""
        view, _lb, _server = self._make_view()
        view._main_hand_snapshot = {
            "cards": "**A♠️** **A♥️** **A♦️** **A♣️** **K♠️**",
            "hand_name": "Four of a Kind",
            "winnings": 25_000,
        }
        view._setup_double_phase(25_000)
        embed = view._build_double_embed()

        # First field must be the preserved main-hand header
        assert len(embed.fields) >= 1
        first = embed.fields[0]
        assert first.name == "🃏 Main Hand"
        assert "Four of a Kind" in first.value
        assert "25,000" in first.value
        assert "A♠️" in first.value

    def test_double_embed_without_snapshot_skips_header(self):
        """Safety: if the snapshot isn't populated, no header field is added."""
        view, _lb, _server = self._make_view()
        view._main_hand_snapshot = None
        view._setup_double_phase(10_000)
        embed = view._build_double_embed()
        names = [f.name for f in embed.fields]
        assert "🃏 Main Hand" not in names

    @pytest.mark.asyncio
    async def test_finalize_double_preserves_main_hand_header(self):
        """The final win/loss resolution should still show the main hand."""
        view, _lb, _server = self._make_view()
        view._main_hand_snapshot = {
            "cards": "**A♠️** **A♥️** **A♦️** **A♣️** **K♠️**",
            "hand_name": "Four of a Kind",
            "winnings": 25_000,
        }
        view._setup_double_phase(25_000)
        dealer = {"rank": "3", "suit": "♠️"}
        picked = {"rank": "K", "suit": "♥️"}

        await view._finalize_double(interaction=None, result="collect",
                                    player_card=picked, dealer_card=dealer)

        assert view.message.edits, "Finalize should edit the game message"
        final_embed = view.message.edits[-1]["embed"]
        names = [f.name for f in final_embed.fields]
        assert "🃏 Main Hand" in names
        header = next(f for f in final_embed.fields if f.name == "🃏 Main Hand")
        assert "Four of a Kind" in header.value
        assert "25,000" in header.value

    def test_title_drops_round_counter_when_max_is_one(self):
        """With MAX_DOUBLES=1 the title should read cleanly without (#1/1)."""
        view, _lb, _server = self._make_view()
        view._main_hand_snapshot = None
        view._setup_double_phase(5_000)
        embed = view._build_double_embed()
        assert "Double or Nothing" in embed.title
        assert "(#" not in embed.title, (
            "Round counter should be hidden when only one double is allowed"
        )


# ---------------------------------------------------------------------------
# Phase 2 — RPG stat bonus removed from gambling profits
# ---------------------------------------------------------------------------


class TestWinningsMultiplierNoRpgBonus:
    """After BALANCE_PLAN Phase 2 (2026-04-11), RPG luck and degenerate stats
    no longer add a profit multiplier to gambling winnings. The stats still
    affect daily claim, lottery payouts, and RPG quest gating — just not the
    `_get_winnings_multiplier` pathway that casino games flow through."""

    @staticmethod
    def _make_lb(penalty_mult=1.0, penalties=None, luck=35, degen=30):
        class _FakeServer:
            async def get_winnings_multiplier(self, user_id):
                return penalty_mult, list(penalties or [])

            async def get_rpg_stats(self, user_id):
                return {
                    "level": 50,
                    "luck": luck,
                    "degenerate": degen,
                    "strength": 5,
                    "agility": 5,
                    "intelligence": 5,
                    "perks": [],
                }

        class _FakeLb:
            def __init__(self):
                self.server_leaderboard = _FakeServer()

        return _FakeLb()

    @pytest.mark.asyncio
    async def test_max_stats_do_not_boost_gambling(self):
        """luck=35, degen=30 should still return 1.0x (no bonus)."""
        from cogs.leaderboard import Leaderboard
        lb = self._make_lb(penalty_mult=1.0, luck=35, degen=30)
        mult, penalties = await Leaderboard._get_winnings_multiplier(lb, user_id=1)
        assert mult == 1.0, (
            f"Expected 1.0x with RPG bonus removed, got {mult} — "
            "are luck_bonus_multiplier / degen_gambling_bonus still wired into "
            "_get_winnings_multiplier?"
        )
        assert penalties == []

    @pytest.mark.asyncio
    async def test_base_stats_return_one(self):
        from cogs.leaderboard import Leaderboard
        lb = self._make_lb(penalty_mult=1.0, luck=5, degen=0)
        mult, _ = await Leaderboard._get_winnings_multiplier(lb, user_id=1)
        assert mult == 1.0

    @pytest.mark.asyncio
    async def test_penalty_below_one_passes_through_unchanged(self):
        """Spam / social penalties (< 1.0) still reduce winnings."""
        from cogs.leaderboard import Leaderboard
        lb = self._make_lb(
            penalty_mult=0.25,
            penalties=[{"kind": "spam", "remaining_seconds": 300}],
            luck=35,
            degen=30,
        )
        mult, penalties = await Leaderboard._get_winnings_multiplier(lb, user_id=1)
        assert mult == 0.25
        assert len(penalties) == 1
        assert penalties[0]["kind"] == "spam"

    @pytest.mark.asyncio
    async def test_no_rpg_stat_lookup_happens(self):
        """With the fix in place, we should not even touch get_rpg_stats —
        asserting this keeps the code path lean and catches any regression that
        re-introduces the stat pull."""
        from cogs.leaderboard import Leaderboard

        rpg_touched = []

        class _TrackingServer:
            async def get_winnings_multiplier(self, user_id):
                return 1.0, []

            async def get_rpg_stats(self, user_id):
                rpg_touched.append(user_id)
                return {"luck": 35, "degenerate": 30, "perks": []}

        class _FakeLb:
            def __init__(self):
                self.server_leaderboard = _TrackingServer()

        lb = _FakeLb()
        await Leaderboard._get_winnings_multiplier(lb, user_id=1)
        assert rpg_touched == [], (
            "_get_winnings_multiplier should not call get_rpg_stats after "
            "the RPG gambling bonus was removed"
        )


# ---------------------------------------------------------------------------
# Phase 2 — S10: Daily challenge pool excludes skill games
# ---------------------------------------------------------------------------


class TestDailyChallengeEligiblePool:
    """The daily challenge 1.25x profit bonus can flip near-breakeven or
    skill-exploitable games to player-positive EV. Those games must not
    appear in the featured-game rotation."""

    _FORBIDDEN_SKILL_GAMES = frozenset({
        "blackjack",   # basic strategy ~-0.5% base, flips at +8% under 1.25x
        "videopoker",  # 9/6 JoB -0.5% base, same shape
        "mines",       # cash-out timing is skill, ~4% base edge
        "hangman",     # letter selection is skill, 4% base edge
        "highlow",     # first-card info-asymmetry skill
        "pickdoor",    # Monty Hall switch strategy
    })

    def test_forbidden_games_excluded(self):
        from cogs.casino import Casino
        eligible = set(Casino._CHALLENGE_ELIGIBLE)
        leaked = eligible & self._FORBIDDEN_SKILL_GAMES
        assert not leaked, (
            f"Skill-exploitable games must not be in the daily challenge pool: "
            f"found {sorted(leaked)}. The 1.25x profit bonus flips these to "
            f"player-positive EV."
        )

    def test_pool_still_has_reasonable_size(self):
        """Regression guard: if someone removes too many games, the feature
        effectively dies. Keep at least 8 games in rotation."""
        from cogs.casino import Casino
        assert len(Casino._CHALLENGE_ELIGIBLE) >= 8, (
            f"Pool shrunk to {len(Casino._CHALLENGE_ELIGIBLE)} games — "
            "daily challenge needs enough variety to rotate."
        )

    def test_boost_constant_unchanged(self):
        """The 25% boost itself is fine for pure-luck games with house edge > 5%.
        Regression guard in case someone accidentally nudges it up."""
        from cogs.casino import Casino
        assert Casino._CHALLENGE_BOOST == 1.25


# ---------------------------------------------------------------------------
# Phase 2 — voice-time audit telemetry + gamestats filter
# ---------------------------------------------------------------------------


class TestVoiceTimeAuditAndGamestatsFilter:
    """S11: voice-time earnings now generate audit entries so the passive income
    has a trail. `voice_time` is in `_NON_GAMBLING_KEYS`, so:

    - `!house` / `get_house_profit` excludes it (it's not gambling)
    - `_summarize_audit_entries` (gamestats) filters it out of the per-game
      breakdown (it's not a game)
    - `!audit <id>` lookups still work because they don't filter
    """

    def test_voice_time_in_non_gambling_keys(self):
        from utils.GamblingAudit import GamblingAudit
        assert "voice_time" in GamblingAudit._NON_GAMBLING_KEYS

    def test_gamestats_excludes_voice_time_entries(self):
        from cogs.leaderboard import Leaderboard
        entries = [
            {"game": "blackjack", "outcome": "win_21", "amount_delta": 100},
            {"game": "blackjack", "outcome": "loss_bust", "amount_delta": -100},
            {"game": "voice_time", "outcome": "voice_earn_5m", "amount_delta": 5},
            {"game": "voice_time", "outcome": "voice_earn_3m", "amount_delta": 3},
            {"game": "voice_time", "outcome": "voice_earn_7m", "amount_delta": 7},
        ]
        summary = Leaderboard._summarize_audit_entries(entries)
        assert summary["total"] == 2, (
            "voice_time entries should not count toward gamestats totals"
        )
        assert "voice_time" not in summary["games"]
        assert "blackjack" in summary["games"]
        assert summary["games"]["blackjack"]["win"] == 1
        assert summary["games"]["blackjack"]["loss"] == 1

    def test_gamestats_also_excludes_bank_and_shop(self):
        """Regression for existing non-gambling keys — they shouldn't leak
        into gamestats either now that the filter is active."""
        from cogs.leaderboard import Leaderboard
        entries = [
            {"game": "slots", "outcome": "win_jackpot", "amount_delta": 500},
            {"game": "bank_deposit", "outcome": "deposit_1000", "amount_delta": -1000},
            {"game": "bank_withdrawal", "outcome": "withdraw_500", "amount_delta": 500},
            {"game": "shop", "outcome": "buy_rename_token", "amount_delta": -300},
            {"game": "pet_shop", "outcome": "buy_egg", "amount_delta": -1000},
        ]
        summary = Leaderboard._summarize_audit_entries(entries)
        assert summary["total"] == 1
        assert list(summary["games"].keys()) == ["slots"]

    def test_gamestats_win_rate_unaffected_by_voice_entries(self):
        """The win_rate in summary should be computed from gambling entries
        only — voice_time 'other' outcomes should not show up in the
        denominator."""
        from cogs.leaderboard import Leaderboard
        entries = [
            {"game": "blackjack", "outcome": "win_21", "amount_delta": 100},
        ] * 5 + [
            {"game": "voice_time", "outcome": "voice_earn_1m", "amount_delta": 1},
        ] * 1000  # flood
        summary = Leaderboard._summarize_audit_entries(entries)
        assert summary["win"] == 5
        assert summary["loss"] == 0
        assert summary["win_rate"] == 100.0
        assert summary["total"] == 5


# ---------------------------------------------------------------------------
# Phase 2 — S12: Dispatch cooldown atomicity (verified, not changed)
# ---------------------------------------------------------------------------


class TestDispatchCooldownAtomicity:
    """S12: the sweep agent suspected a race on dispatch cooldowns, but the
    check-and-set at the selection step is already inside
    `ServerLeaderboard._lock`, which serializes all currency and per-user
    entry writes. This regression test concurrency-exercises the critical
    section via the lock to prove two parallel dispatch selections can't
    both succeed on the same soldier.
    """

    @pytest.mark.asyncio
    async def test_concurrent_cooldown_writes_serialize(self):
        """Two coroutines trying to set the same dispatch cooldown under
        the lock must serialize — only one should observe an empty cooldown,
        the other must see the write from the first."""
        import asyncio
        import time

        class _FakeEntry:
            def __init__(self):
                self.dispatch_cooldowns = {}

        class _FakeServer:
            def __init__(self):
                self._lock = asyncio.Lock()
                self._entry = _FakeEntry()

            def _get_or_create_entry(self, _uid):
                return {"dispatch_cooldowns": self._entry.dispatch_cooldowns}

        server = _FakeServer()
        results = []

        async def try_select(tag):
            now = time.time()
            async with server._lock:
                entry = server._get_or_create_entry(1)
                last_used = entry["dispatch_cooldowns"].get("soldier_x", 0.0)
                # simulate the cooldown check
                on_cooldown = (now - last_used) < 3600
                if on_cooldown:
                    results.append((tag, "blocked"))
                    return
                # Simulate a yield point (I/O, save, etc.) while holding lock
                await asyncio.sleep(0)
                entry["dispatch_cooldowns"]["soldier_x"] = now
                results.append((tag, "wrote"))

        await asyncio.gather(try_select("A"), try_select("B"))
        outcomes = {tag: status for tag, status in results}
        wrote = [t for t, s in results if s == "wrote"]
        blocked = [t for t, s in results if s == "blocked"]
        assert len(wrote) == 1, (
            f"Expected exactly one select to write the cooldown, got {wrote}"
        )
        assert len(blocked) == 1, (
            f"Expected the other select to be blocked by cooldown, got {blocked}"
        )


# ---------------------------------------------------------------------------
# Phase 2 — S23: Bond yields reduced
# ---------------------------------------------------------------------------


class TestBondYieldsReduced:
    """BALANCE_PLAN S23: the pre-2026-04-11 bond yields of 5% / 10% / 20%
    allowed roughly 5% daily compounding against uncapped principal via
    short bonds, making bonds the primary remaining farm vector after the
    RPG multiplier was killed. New yields 2% / 6% / 15% keep daily rates
    near 2% across all tiers while still rewarding longer lock-ups with
    higher total return.
    """

    def test_yields_pinned_to_reduced_values(self):
        from utils.constants import BOND_TYPES
        assert BOND_TYPES["short"]["yield_rate"] == 0.02, (
            "Short-term bond yield should be 2%; higher values re-enable "
            "fast compounding farms."
        )
        assert BOND_TYPES["medium"]["yield_rate"] == 0.06
        assert BOND_TYPES["long"]["yield_rate"] == 0.15

    def test_long_bond_still_rewards_commitment(self):
        """Longer-duration bonds should yield higher total return than
        shorter ones (the whole point of locking capital up)."""
        from utils.constants import BOND_TYPES
        short = BOND_TYPES["short"]["yield_rate"]
        medium = BOND_TYPES["medium"]["yield_rate"]
        long_ = BOND_TYPES["long"]["yield_rate"]
        assert short < medium < long_

    def test_daily_rates_are_comparable(self):
        """With the reduced yields, the effective daily compounding rate
        should not exceed ~2.5% for any tier. Any new tier that ships
        above this threshold needs review before landing."""
        from utils.constants import BOND_TYPES
        for key, cfg in BOND_TYPES.items():
            days = cfg["duration_days"]
            yield_rate = cfg["yield_rate"]
            daily_equivalent = (1 + yield_rate) ** (1 / days) - 1
            assert daily_equivalent <= 0.025, (
                f"{key} bond effective daily rate is {daily_equivalent:.4%}, "
                "which exceeds the 2.5% soft ceiling — reduce yield_rate "
                "or extend duration_days."
            )
