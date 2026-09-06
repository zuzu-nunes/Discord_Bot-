import sys
import types

import pytest


# Allow running poker tests before treys is installed by stubbing the module at import time.
if "treys" not in sys.modules:
    fake_treys = types.ModuleType("treys")

    class Deck:
        def __init__(self):
            self._cursor = 1

        def draw(self, count: int):
            cards = list(range(self._cursor, self._cursor + int(count)))
            self._cursor += int(count)
            if int(count) == 1:
                return cards[0]
            return cards

    class Card:
        @staticmethod
        def int_to_str(card_int):
            # Keep output stable for embed/card formatting.
            return "As"

    class Evaluator:
        def evaluate(self, board, hand):
            # Lower score is better in treys; deterministic winner based on hole cards.
            return min(hand)

        def get_rank_class(self, score):
            return 1

        def class_to_string(self, rank_class):
            return "High Card"

    fake_treys.Deck = Deck
    fake_treys.Card = Card
    fake_treys.Evaluator = Evaluator
    sys.modules["treys"] = fake_treys


class FakeResponse:
    def __init__(self):
        self._done = False
        self.deferred = False
        self.messages = []
        self.edits = []

    def is_done(self):
        return self._done

    async def send_message(self, content=None, embed=None, ephemeral=False):
        self._done = True
        self.messages.append(
            {"content": content, "embed": embed, "ephemeral": bool(ephemeral)}
        )

    async def edit_message(self, content=None, embed=None, view=None):
        self._done = True
        self.edits.append({"content": content, "embed": embed, "view": view})

    async def defer(self):
        self._done = True
        self.deferred = True


class FakeInteraction:
    def __init__(self, user_id: int):
        self.user = types.SimpleNamespace(id=int(user_id), display_name=f"P{user_id}", name=f"p{user_id}")
        self.response = FakeResponse()
        self.original_edits = []

    async def edit_original_response(self, content=None, embed=None, view=None):
        self.original_edits.append({"content": content, "embed": embed, "view": view})


class FakeMessage:
    def __init__(self):
        self.edits = []

    async def edit(self, content=None, embed=None, view=None):
        self.edits.append({"content": content, "embed": embed, "view": view})


class FakeChannel:
    def __init__(self, channel_id: int = 1):
        self.id = int(channel_id)
        self.sent_messages = []

    async def send(self, content=None, embed=None, view=None):
        msg = FakeMessage()
        msg.jump_url = f"https://discord.com/channels/0/{self.id}/fake"
        self.sent_messages.append({"content": content, "embed": embed, "view": view, "message": msg})
        return msg


class FakeMember:
    def __init__(self, user_id: int, display_name: str):
        self.id = int(user_id)
        self.display_name = display_name
        self.name = display_name.lower()


class FakeServerLeaderboard:
    def __init__(self, balances: dict[int, int]):
        self.balances = {int(uid): int(balance) for uid, balance in balances.items()}
        self.modify_calls = []
        self.record_calls = []
        self.fail_users_once = set()
        self._rpg_stats = {}

    async def get_user_stats(self, user_id: int):
        return {"currency": int(self.balances.get(int(user_id), 0))}

    async def modify_currency(self, user_id: int, amount: int, allow_negative: bool = False):
        user_id = int(user_id)
        amount = int(amount)
        before = int(self.balances.get(user_id, 0))

        if user_id in self.fail_users_once and not allow_negative:
            self.fail_users_once.remove(user_id)
            return {"success": False, "reason": "Injected failure"}

        if amount < 0 and not allow_negative and before < abs(amount):
            return {"success": False, "reason": "Insufficient funds."}

        after = before + amount
        if not allow_negative and after < 0:
            return {"success": False, "reason": "Insufficient funds."}

        self.balances[user_id] = after
        self.modify_calls.append((user_id, amount, bool(allow_negative)))
        return {
            "success": True,
            "amount_changed": amount,
            "previous_balance": before,
            "new_balance": after,
        }

    async def record_game_result(self, user_id: int, game_key: str, won: bool):
        self.record_calls.append((int(user_id), str(game_key), bool(won)))
        return {"success": True}

    async def get_rpg_stats(self, user_id: int):
        user_id = int(user_id)
        default = {
            "level": 1, "xp": 0,
            "strength": 5, "agility": 5, "intelligence": 5, "luck": 5,
            "degenerate": 0, "unspent_stat_points": 0, "perk_points": 0, "perks": [],
        }
        return dict(self._rpg_stats.get(user_id, default))

    async def award_rpg_xp(self, user_id: int, xp_gained: int):
        user_id = int(user_id)
        default = {
            "level": 1, "xp": 0,
            "strength": 5, "agility": 5, "intelligence": 5, "luck": 5,
            "degenerate": 0, "unspent_stat_points": 0, "perk_points": 0, "perks": [],
        }
        rpg = self._rpg_stats.setdefault(user_id, dict(default))
        rpg["xp"] = rpg.get("xp", 0) + max(0, int(xp_gained))
        leveled_up = False
        stat_increased = None
        xp_needed = rpg["level"] * 100
        if rpg["xp"] >= xp_needed:
            rpg["xp"] -= xp_needed
            rpg["level"] += 1
            leveled_up = True
            stat_increased = "attack"
            rpg["attack"] = rpg.get("attack", 5) + 1
        return {
            "leveled_up": leveled_up,
            "new_level": rpg["level"],
            "stat_increased": stat_increased,
            "xp": rpg["xp"],
            "xp_to_next": rpg["level"] * 100,
            "rpg": dict(rpg),
        }

    def _invalidate_stats_cache(self, user_id: int) -> None:
        pass


class FakeGamblingAudit:
    def __init__(self):
        self._records = []

    async def record_result(self, **kwargs):
        entry = {"audit_id": f"FAKE-{len(self._records)}", **kwargs}
        self._records.append(entry)
        return entry

    def get_recent_transaction_count(self, user_id, window_seconds=3600):
        return sum(1 for r in self._records if r.get("user_id") == user_id)

    async def claim_refund_target(self, audit_id):
        for r in self._records:
            if r.get("audit_id") == audit_id:
                return r
        return None


class FakeGameMgmt:
    def __init__(self):
        self._states = {}

    def is_enabled(self, game_key):
        return self._states.get(game_key, True)

    async def set_enabled(self, game_key, enabled):
        self._states[game_key] = enabled


class FakeLeaderboardCog:
    def __init__(self, server_leaderboard: FakeServerLeaderboard):
        self.server_leaderboard = server_leaderboard
        self.audit_rows = []

    @staticmethod
    def _get_audit_identity(member):
        return {
            "username": getattr(member, "name", None),
            "display_name": getattr(member, "display_name", None),
            "global_name": None,
            "nickname": None,
        }

    async def _record_audited_transaction(self, **kwargs):
        audit_id = f"PKR{len(self.audit_rows) + 1:04d}"
        row = dict(kwargs)
        row["audit_id"] = audit_id
        self.audit_rows.append(row)
        return {
            "audit_id": audit_id,
            "show_warning": False,
            "recent_count": len(self.audit_rows),
        }


class FakeBot:
    def __init__(self, leaderboard_cog: FakeLeaderboardCog):
        self._leaderboard_cog = leaderboard_cog

    def get_cog(self, name: str):
        if name == "Leaderboard":
            return self._leaderboard_cog
        return None


@pytest.fixture
def poker_env():
    def _factory(player_ids: list[int], *, buy_in: int = 100, balances: dict[int, int] | None = None,
                 use_channel: bool = False):
        from cogs.poker import PokerTableView

        member_map = {
            int(pid): FakeMember(int(pid), f"P{pid}")
            for pid in player_ids
        }
        players = {
            int(pid): {
                "member": member_map[int(pid)],
                "hand": [],
                "status": "active",
                "bet_this_round": 0,
                "committed_total": int(buy_in),
            }
            for pid in player_ids
        }

        effective_balances = balances or {int(pid): 10_000 for pid in player_ids}
        server_leaderboard = FakeServerLeaderboard(effective_balances)
        leaderboard_cog = FakeLeaderboardCog(server_leaderboard)
        bot = FakeBot(leaderboard_cog)
        channel = FakeChannel() if use_channel else None
        poker_cog = types.SimpleNamespace(bot=bot, _active_poker_lobbies={})

        pot = int(buy_in) * len(player_ids)
        view = PokerTableView(poker_cog, channel=channel, players=players, pot=pot, buy_in=int(buy_in))
        view.message = FakeMessage()

        return {
            "view": view,
            "leaderboard_cog": leaderboard_cog,
            "server_leaderboard": server_leaderboard,
            "members": member_map,
            "poker_cog": poker_cog,
            "channel": channel,
        }

    return _factory


@pytest.fixture
def real_leaderboard(tmp_path):
    """Create a real ServerLeaderboard backed by a temp file."""
    from utils.ServerLeaderboard import ServerLeaderboard

    data_file = str(tmp_path / "test_leaderboard.json")
    return ServerLeaderboard(data_file=data_file)

