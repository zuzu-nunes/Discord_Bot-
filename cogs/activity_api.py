"""HTTP economy API for the Discord Activity (embedded web app).

The Discord Activity (see ``docs/DISCORD_ACTIVITY_PLAN.md``) runs as a separate
web application and **cannot** touch the bot's JSON data directly — only one
process may safely hold the :class:`ServerLeaderboard` ``asyncio.Lock``. This
cog exposes a small authenticated ``aiohttp`` API so the Activity's *backend*
(never the browser) can read balances/buffs and move currency through the same
``ServerLeaderboard`` methods the bot itself uses, preserving the
single-writer / single-lock invariant described in ``CLAUDE.md``.

Request flow
------------
    browser / iframe
        -> Activity backend   (validates the Discord OAuth2 access token,
                               derives the real user_id, holds the shared secret)
        -> THIS API           (authenticated by a shared bearer secret)
        -> ServerLeaderboard  (the single writer)

Security model
--------------
* Every request (except ``/api/health``) must carry
  ``Authorization: Bearer <ACTIVITY_API_SECRET>``.
* The server **only starts when ``ACTIVITY_API_SECRET`` is set**, so a default
  bot deployment is completely unaffected — the cog loads, the server stays
  off, and no port is opened.
* Binds to ``127.0.0.1`` by default. Override with ``ACTIVITY_API_HOST`` /
  ``ACTIVITY_API_PORT``. Only expose it on a private network the Activity
  backend can reach; never the public internet.

Money model
-----------
Every game settles server-side in its own handler (REST single-player games and
the WebSocket multiplayer rooms): the stake is deducted with
``allow_negative=False`` and the resolution is credited and audited atomically
under a per-game lock, so balances and ``!house`` accounting stay consistent.
There is intentionally NO generic client-driven "credit me this payout"
endpoint — the server is always authoritative on the amount.

Idempotency
-----------
Money-moving handlers that accept an ``idempotency_key`` cache the result by key
so the Activity backend can retry safely across network hiccups without moving
money twice.

Game keys
---------
Only the Activity game keys in :data:`ACTIVITY_GAME_KEYS` are accepted, so the
API can never be used to forge audit entries for arbitrary games.
"""

from __future__ import annotations

import asyncio
import collections
import html
import ipaddress
import json
import logging
import math
import os
import random
import secrets
import socket
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from discord.ext import commands

from utils.mc_economy import McEconomyAPI
from utils.activity_scores import ActivityScores
from utils.bug_reports import BugReports
from utils.poker_table import PokerTable
from utils.xtreme_holdem_game import XtremeHoldemGame, PLAY_DECISION
from utils.xtreme_table import XtremeTable
from utils.wavelength_table import WavelengthTable
from utils.constants import (
    WAVELENGTH_VOICE_CATEGORY_ID, WAVELENGTH_CLUE_SECONDS, WAVELENGTH_GUESS_SECONDS,
    CODENAMES_CLUE_SECONDS, LOTTERY_MAX_TICKETS_PER_DRAW, LOTTERY_DIGITS,
    LOTTERY_CONSOLATION_PRIZES,
)
from utils.gin_rummy import GinRummyGame, ai_take_turn as gin_ai_take_turn
from utils.cribbage_game import CribbageGame
from utils.risk_game import RiskGame
from utils.liars_dice import LiarsDiceTable
from utils.dogbowl_game import DogbowlGame, ANIMAL_OPTIONS as DB_ANIMAL_OPTIONS
from utils.orbital_golf_game import OrbitalGolfGame, HOLES as OG_HOLES, MAX_STROKES as OG_MAX_STROKES
from utils.battleship_game import BattleshipGame
from utils.imposter_game import ImposterTable
from utils.codenames_game import CodenamesTable
from utils.gauntlet_game import GauntletTable, EASY_ROUNDS, HARD_ROUNDS
from utils.wrestling_game import WrestleMatch
from utils.royale_game import RoyaleGame
from utils.prophunt_game import PropHuntGame
from utils.marble_game import MarbleRace, marble_payouts, COURSE_TYPES as MARBLE_COURSES
from utils.apologies_game import ApologiesGame, PAWNS as APOLOGIES_PAWNS
from utils.tower_game import TowerGame
from utils.puzzle2048 import Game2048, MILESTONES as P2048_MILESTONES
from utils.solitaire_game import SolitaireGame, daily_seed as solitaire_daily_seed
from utils.steam_api import SteamAPI, SteamAPIError, SteamNotConfigured, SteamNotFound
from utils.wheel_presets import WheelPresets
# Strategy tips shared with the prefix-command game so the activity gives the
# exact same advice (per-phase + showdown recap/strategy). One source, so the
# two surfaces can never drift apart.
from utils import xtreme_tips as _xth_tips
from utils.xtreme_tips import build_showdown_tips as _build_showdown_tips
from utils.overwatch_api import OverwatchAPIError, PlayerNotFoundError
from utils.fortnite_api import FortniteAPI, FortniteAPIError
from utils.overwatch_constants import (
    PLATFORM_ALIASES, REGION_ALIASES, DIVISION_ALIASES,
    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION,
)
from utils.video_poker_game import VideoPokerGame
from utils.blackjack_game import BlackjackGame, RANKS as BJ_RANKS, SUITS as BJ_SUITS
from utils.casino_logic.cards import calculate_bj_score
from utils.highlow_game import HighLowGame
from utils import slots_game
from utils import horserace_game
from utils import war_game, baccarat_game, roulette_game, keno_game, plinko_game, craps_game, scratch_game
from utils.mines_game import MinesGame

try:
    from utils.constants import COMMODITY_ASSETS
except Exception:  # pragma: no cover - constants always present in practice
    COMMODITY_ASSETS = {}

from utils.achievements import ACHIEVEMENTS
from utils.quest_generator import generate_quest
from utils.rpg_stats import get_effective_stat, apply_quest_reward_modifiers, apply_xp_modifiers
from utils.ServerLeaderboard import get_social_tier
from utils.pet_battle_sim import simulate as pet_simulate
from utils.pet_models import create_pet_instance, recalculate_stats, award_xp, PVE_DAILY_LIMIT
from utils.pet_data import SPECIES
from utils.ServerLeaderboard import (
    SHOP_LUCK_CHARM_DURATION, SHOP_IMMUNITY_DURATION, SHOP_CURSE_DURATION,
    TRIVIA_EASY_REWARD_AMOUNT, TRIVIA_MEDIUM_REWARD_AMOUNT, TRIVIA_HARD_REWARD_AMOUNT,
)

# Buff items buyable + activated directly from the activity (self-applied unless
# target=True). Costs mirror SHOP_ITEMS in cogs/leaderboard.py.
BUFF_SHOP = {
    "luck_charm": {"name": "🍀 Lucky Charm", "cost": 25_000, "field": "luck_charm_expires_at", "duration": SHOP_LUCK_CHARM_DURATION, "target": False, "desc": "+10% gambling wins for 60 minutes."},
    "lotto_boost": {"name": "🍀 Lottery Multiplier", "cost": 50_000, "field": "lotto_boost_pending", "value": True, "target": False, "desc": "Your next lottery ticket counts 10×."},
    "immunity": {"name": "🛡️ Immunity", "cost": 200_000, "field": "immunity_expires_at", "duration": SHOP_IMMUNITY_DURATION, "target": False, "desc": "Blocks the next curse/heist for 24h."},
    "curse": {"name": "☠️ Curse", "cost": 100_000, "field": "curse_expires_at", "duration": SHOP_CURSE_DURATION, "target": True, "desc": "Void a target's next gambling win (24h)."},
}
TRIVIA_REWARDS = {"easy": TRIVIA_EASY_REWARD_AMOUNT, "medium": TRIVIA_MEDIUM_REWARD_AMOUNT, "hard": TRIVIA_HARD_REWARD_AMOUNT}

# Overwatch ability quiz — mirrors cogs/overwatch.py (QUIZ_GAME_KEY / reward
# range). The "owquiz" game key is already registered in utils/GameMgmt.py,
# ServerLeaderboard stats, and the audit display maps, so no new game wiring is
# needed. A short per-user cooldown caps free-Bucks farming in the activity,
# which (unlike the Discord command) has no 15s message countdown.
OW_QUIZ_GAME_KEY = "owquiz"
OW_QUIZ_REWARD_MIN = 5
OW_QUIZ_REWARD_MAX = 20
OW_QUIZ_COOLDOWN_SECONDS = 20

# Fortnite cosmetics quiz ("name this skin") — same no-stake reward model as the
# Overwatch quiz. The "fortnitequiz" game key is registered in utils/GameMgmt.py,
# ServerLeaderboard stats, the leaderboard display maps, and excluded from house
# profit in utils/GamblingAudit._NON_GAMBLING_KEYS.
FN_QUIZ_GAME_KEY = "fortnitequiz"
FN_QUIZ_REWARD_MIN = 5
FN_QUIZ_REWARD_MAX = 20
FN_QUIZ_COOLDOWN_SECONDS = 20

# Premium animated activity themes — permanent one-time unlocks bought with
# Bucks. Ownership is stored as an inventory item (qty 1) on the user record so
# it survives reloads and is readable via the existing /inventory endpoint. The
# `id` doubles as the inventory key AND the client `data-theme` value. These are
# activity-only cosmetics and intentionally NOT in SHOP_ITEMS (so they don't
# leak into the bot's !buy / !shop / help pages).
THEME_ITEMS = {
    "theme_bubbles": {"name": "🫧 Bubbles Theme", "cost": 75_000, "desc": "Animated theme: slow rising translucent bubbles."},
    "theme_chips": {"name": "🪙 Raining Chips Theme", "cost": 75_000, "desc": "Animated theme: a steady fall of golden chips."},
    "theme_starfield": {"name": "🌌 Starfield Theme", "cost": 75_000, "desc": "Animated theme: drifting, twinkling stars."},
    "theme_aurora": {"name": "🌠 Aurora Theme", "cost": 75_000, "desc": "Animated theme: a slow-shifting aurora gradient."},
    "theme_neon": {"name": "🎆 Neon Nights Theme", "cost": 75_000, "desc": "Animated theme: a saturated multicolor neon sweep."},
    "theme_prism": {"name": "🌈 Prism Theme", "cost": 75_000, "desc": "Animated theme: a soft multicolor wash drifting through the spectrum."},
    "theme_inferno": {"name": "🔥 Inferno Theme", "cost": 90_000, "desc": "Animated theme: glowing embers rising through the dark."},
    "theme_frost": {"name": "❄️ Frost Theme", "cost": 90_000, "desc": "Animated theme: gentle drifting snowfall."},
    "theme_fireworks": {"name": "🎇 High Roller Theme", "cost": 120_000, "desc": "Animated theme: celebratory fireworks bursting overhead."},
}

# Curated popular tickers for the bank-view stock autocomplete. The bot can
# actually trade any yfinance ticker; this is just the suggestion list (served
# from the bot so it works behind the Discord proxy/CSP).
POPULAR_STOCKS = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "NFLX", "AMD", "INTC",
    "DIS", "BABA", "JPM", "V", "MA", "WMT", "KO", "PEP", "MCD", "NKE",
    "BA", "GE", "F", "GM", "T", "VZ", "PFE", "XOM", "CVX", "COST",
    "SPY", "QQQ", "VOO", "DIA",
]

logger = logging.getLogger(__name__)

# Activity-only game keys. Visual counterparts of bot games are tracked
# separately (see KNOWN_GAMES in utils/GameMgmt.py). The driving sim is a
# standalone Activity game. Keep this in sync with KNOWN_GAMES.
ACTIVITY_GAME_KEYS = frozenset({
    "visualxtremeholdem",
    "visualpoker",
    "drivingsim",
    "visualcoinflip",
    "visualvideopoker",
    "visualblackjack",
    "visualslots",
    "visualhighlow",
    "visualhorserace",
    "visualwar",
    "visualbaccarat",
    "visualroulette",
    "visualkeno",
    "visualplinko",
    "visualmines",
})

# Outcomes the settle endpoint accepts and how they map for the audit log.
_VALID_SETTLE_OUTCOMES = frozenset({"win", "loss", "push"})

# Cap on remembered idempotency keys (oldest evicted). Plenty for Activity volume.
_IDEMPOTENCY_CACHE_MAX = 4096

# How long a validated Discord access token -> user identity is cached, to avoid
# hitting Discord's /oauth2/@me on every request.
_TOKEN_CACHE_TTL = 300.0


class ActivityAPI(commands.Cog):
    """Runs an authenticated aiohttp economy API for the Discord Activity.

    Opt-in: the HTTP server only starts if ``ACTIVITY_API_SECRET`` is set in the
    environment. Otherwise the cog loads but does nothing, so existing bot
    deployments are unaffected.
    """

    def __init__(self, bot):
        self.bot = bot
        self._secret = os.getenv("ACTIVITY_API_SECRET")
        self._host = os.getenv("ACTIVITY_API_HOST", "127.0.0.1")
        try:
            self._port = int(os.getenv("ACTIVITY_API_PORT", "8765"))
        except ValueError:
            self._port = 8765
        self._runner: web.AppRunner | None = None
        # Discord OAuth2 app credentials (same application that runs the bot).
        # Used server-side for the code->token exchange; the secret never leaves
        # the bot process.
        self._client_id = os.getenv("DISCORD_CLIENT_ID")
        self._client_secret = os.getenv("DISCORD_CLIENT_SECRET")
        # Optional: directory of the built Vite client (activity/dist) to serve
        # from this same origin so one Cloudflare tunnel covers client + API.
        self._static_dir = os.getenv("ACTIVITY_STATIC_DIR")
        # Open MCEconomic API: lets a Minecraft server treat this bot as the
        # authoritative owner of player bank accounts. Rides on this app so one
        # tunnel covers the Activity client and the game server alike, but keeps
        # its own bearer token and its own module -- it is a documented external
        # protocol, not part of the Activity's surface. Inert unless
        # MC_ECONOMY_SECRET is set.
        self.mc_economy = McEconomyAPI(
            bot,
            links_getter=lambda: getattr(self.economy, "mc_links", None),
            ledger_getter=lambda: getattr(self.economy, "ledger", None),
            lb_getter=lambda: self.lb,
        )
        # Cached client build version, keyed by index.html mtime so a redeploy
        # (new dist) is detected without re-hashing on every poll. The running
        # client compares this against the value it saw on load to surface an
        # "update available" toast. ``(mtime, {"version", "built_at"})``.
        self._client_version_cache: tuple[float, dict] | None = None
        self._http: aiohttp.ClientSession | None = None
        # Serializes economy-mutating requests so concurrent duplicate calls
        # cannot double-spend before an idempotency key is recorded.
        self._txn_lock = asyncio.Lock()
        # idempotency_key -> stored JSON-able response dict.
        self._idempotency: "collections.OrderedDict[str, dict]" = collections.OrderedDict()
        # Discord access token -> (identity dict, expires_at unix). Short TTL.
        self._token_cache: dict[str, tuple[dict, float]] = {}
        # user_id -> last paper-towel-toss reward unix time (rate-limit the gag).
        self._toss_reward_at: dict[int, float] = {}
        # user_id -> last strip-club crowd-tip unix time (rate-limit the payout).
        self._strip_tip_at: dict[int, float] = {}
        # user_id -> last private-room tip unix time (rate-limit performer payouts).
        self._strip_room_tip_at: dict[int, float] = {}
        # user_id -> last private-room canned-comment unix time (rate-limit relay).
        self._strip_say_at: dict[int, float] = {}
        # user_id -> last proximity-chat unix time (rate-limit the relay).
        self._floor_chat_at: dict[int, float] = {}
        # Driving-sim best-lap leaderboard store.
        self.scores = ActivityScores()
        # Realtime poker: one shared table (v1), connections keyed by a per-seat
        # pid so the same user can occupy multiple seats (handy for dev testing).
        self.poker_table = PokerTable()
        self.poker_conns: dict[str, dict] = {}  # pid -> {ws, uid, name, buyin}
        self.poker_lock = asyncio.Lock()
        self._poker_seat_seq = 0
        # Active single-player Xtreme Hold'em hands, keyed by user id.
        self.xth_games: dict[int, dict] = {}
        # Multiplayer Xtreme Hold'em: one shared table + WS connections.
        self.xt_table = XtremeTable()
        self.xt_conns: dict[str, dict] = {}
        self.xt_lock = asyncio.Lock()
        self._xt_seat_seq = 0
        self._xt_settled_hand: int | None = None
        # Active video poker hands, keyed by user id.
        self.vp_games: dict[int, dict] = {}
        # Active blackjack / high-low / mines hands, keyed by user id.
        self.bj_games: dict[int, dict] = {}
        self.hl_games: dict[int, dict] = {}
        self.mines_games: dict[int, dict] = {}
        # Active RPG quests, keyed by user id.
        self.quest_games: dict[int, dict] = {}
        # Active trivia questions, keyed by user id (single-player).
        self.trivia_games: dict[int, dict] = {}
        # Active Overwatch ability-quiz questions, keyed by user id.
        self.ow_quiz_games: dict[int, dict] = {}
        # Per-user monotonic timestamp of the last *rewarded* OW quiz (anti-farm).
        self.ow_quiz_cooldowns: dict[int, float] = {}
        # Fortnite cosmetics-quiz state (mirrors the OW quiz).
        self.fortnite = FortniteAPI()
        self.fn_quiz_games: dict[int, dict] = {}
        self.fn_quiz_cooldowns: dict[int, float] = {}
        # Multiplayer "Everyone Trivia" table (shared, WS).
        self.trivia_table: dict = {"seats": {}, "state": "waiting", "q": None, "answers": {}, "round": 0, "last": None}
        self.trivia_lock = asyncio.Lock()
        self._trivia_seat_seq = 0
        # Multiplayer Wavelength table (shared, WS).
        self.wl_table = WavelengthTable()
        self.wl_conns: dict[str, dict] = {}
        self.wl_spectators: dict[str, dict] = {}  # sid -> {ws, name}
        self.wl_lock = asyncio.Lock()
        self._wl_seat_seq = 0
        self._wl_settled_round: int | None = None
        # Wavelength psychic-mute + clue timer (see _wl_sync). No voice moves —
        # moving a player would close their Discord activity.
        self._wl_phase_key: tuple | None = None       # (round_no, state) last seen
        self._wl_clue_task: asyncio.Task | None = None
        self._wl_clue_deadline: float | None = None   # unix ts the clue expires
        self._wl_guess_task: asyncio.Task | None = None
        self._wl_guess_deadline: float | None = None  # unix ts the guess window expires
        self._wl_notice: str | None = None            # one-line banner for clients
        self._wl_muted: set[int] = set()              # uids WE server-muted
        self._wl_unmute_pending: set[int] = set()     # left voice while muted
        # In-progress activity Wordle boards, keyed by user id. Finished days
        # live in the Casino cog's shared _wordle_played_today store.
        self.wordle_games: dict[int, dict] = {}
        self._wordle_results_fallback: dict[int, dict] = {}
        # Gin Rummy rooms: "shared" head-to-head + per-user vs-AI rooms.
        self.gr_rooms: dict[str, dict] = {}
        self.gr_lock = asyncio.Lock()
        self._gr_seat_seq = 0
        # Cribbage: one shared 2-seat room.
        self.cb_room: dict | None = None
        self.cb_lock = asyncio.Lock()
        self._cb_seat_seq = 0
        # Risk: one shared room (lobby -> game), like the poker/xtreme tables.
        self.risk_room: dict | None = None
        self.risk_lock = asyncio.Lock()
        self._risk_seat_seq = 0
        # Live Derby (pari-mutuel horse betting): one shared room.
        self.derby_room: dict | None = None
        self.derby_lock = asyncio.Lock()
        self._derby_seat_seq = 0
        # Pet tournament bracket: one shared room.
        self.pt_room: dict | None = None
        self.pt_lock = asyncio.Lock()
        self._pt_seat_seq = 0
        # Liar's Dice: one shared room.
        self.ld_room: dict | None = None
        self.ld_lock = asyncio.Lock()
        self._ld_seat_seq = 0
        # Dogbowl: one shared room.
        self.db_room: dict | None = None
        self.db_lock = asyncio.Lock()
        self._db_seat_seq = 0
        # Movie Theater (Watch Party): one shared room, no economy.
        self.th_room: dict | None = None
        self.th_lock = asyncio.Lock()
        self._th_seat_seq = 0
        # Orbital Golf: one shared room.
        self.og_room: dict | None = None
        self.og_lock = asyncio.Lock()
        self._og_seat_seq = 0
        # Battleship: one shared 2-seat room.
        self.bs_room: dict | None = None
        self.bs_lock = asyncio.Lock()
        self._bs_seat_seq = 0
        # Poker sit-n-go tournament room (shared, WS).
        self.tour_room: dict | None = None
        self.tour_lock = asyncio.Lock()
        self._tour_seat_seq = 0
        # Imposter / Codenames / Gauntlet party rooms (shared, WS).
        self.imp_room: dict | None = None
        self.imp_lock = asyncio.Lock()
        self._imp_seat_seq = 0
        self.ap_room: dict | None = None
        self.ap_lock = asyncio.Lock()
        self._ap_seat_seq = 0
        self.cn_room: dict | None = None
        self.cn_lock = asyncio.Lock()
        self._cn_seat_seq = 0
        self.gt_room: dict | None = None
        self.gt_lock = asyncio.Lock()
        self._gt_seat_seq = 0
        # Wrestling ring (1v1 PvP, spectators, round-robin queue of fighters).
        self.wrestle_room: dict | None = None
        self.wrestle_lock = asyncio.Lock()
        self._wrestle_seq = 0
        # Bucks Royale (real-time twin-stick battle royale, lobby -> live arena).
        self.royale_room: dict | None = None
        self.royale_lock = asyncio.Lock()
        self._royale_seat_seq = 0
        self.marble_room: dict | None = None
        self.marble_lock = asyncio.Lock()
        self._marble_seat_seq = 0
        # Hide & Hunt (real-time asymmetric prop hunt, lobby -> rounds).
        self.prophunt_room: dict | None = None
        self.prophunt_lock = asyncio.Lock()
        self._prophunt_seat_seq = 0
        # Custom Wheel (non-gambling): one shared lobby; the "wheelmaster" (oldest
        # connection) owns the item list + spins; others propose items to accept/
        # deny. No stake/economy. {master, conns, items, proposals, spin, theme}.
        self.wheel_room: dict | None = None
        self.wheel_lock = asyncio.Lock()
        self._wheel_seat_seq = 0
        self._wheel_item_seq = 0
        # Saved wheels (per-user, JSON-backed): the lobby itself is in-memory and
        # dies when the last player leaves, so this store is the only way a wheel
        # survives a restart or comes back the next day.
        self.wheel_presets = WheelPresets()
        # Casino Experience (beta): walkable 3D casino floor. Pure presence /
        # position-sync hub — no economy here; money only moves inside the games
        # players launch from a station. {conns: {pid: {ws,uid,name,pose,look}}}.
        self.floor_room: dict | None = None
        self.floor_lock = asyncio.Lock()
        self._floor_seat_seq = 0
        # Traffic-signal authority: the server owns the intersection's signal cycle
        # (monotonic clock) and broadcasts the phase clock so every client renders the
        # SAME lights AND the server's sidewalk-stripper crossings match what players
        # see. monotonic so an NTP step can't jump the lights / desync a crossing.
        self._signal_epoch = time.monotonic()
        # Strong refs for fire-and-forget real-time state sends (so the GC can't
        # cancel a pending broadcast task mid-flight).
        self._rt_send_tasks: set = set()
        # The Tower (solo crash climb), keyed by user id.
        self.tower_games: dict[int, dict] = {}
        # Daily 2048 + solitaire boards, keyed by user id.
        self.p2048_games: dict[int, dict] = {}
        self.sol_games: dict[int, dict] = {}
        # Bug reports submitted from the Activity (JSON-backed store).
        self.bug_reports = BugReports()
        # uid -> display name cache (audits/leaderboards never show raw ids).
        self._name_cache: dict[int, str] = {}
        # uid -> avatar CDN url ("" = resolved-but-none, avoids re-lookup).
        self._avatar_cache: dict[int, str] = {}

    # ── lifecycle ──────────────────────────────────────────────────────
    async def cog_load(self) -> None:
        if not self._secret:
            logger.info(
                "ActivityAPI: ACTIVITY_API_SECRET not set — economy API server "
                "disabled (this is normal for a standard bot deployment)."
            )
            return
        app = self.build_app()
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self._host, self._port)
        await site.start()
        logger.info(
            "ActivityAPI: economy API listening on http://%s:%d", self._host, self._port
        )

    def cog_unload(self) -> None:
        if self._runner is not None:
            # cog_unload is sync; schedule async cleanup on the bot loop.
            self.bot.loop.create_task(self._runner.cleanup())
            self._runner = None
        if self._http is not None and not self._http.closed:
            self.bot.loop.create_task(self._http.close())
            self._http = None
        # Close the Fortnite API client's own aiohttp session.
        try:
            self.bot.loop.create_task(self.fortnite.close())
        except Exception:
            pass
        # Never leave a player server-muted on shutdown.
        self._wl_cancel_clue_timer()
        self._wl_cancel_guess_timer()
        if self._wl_muted:
            try:
                self.bot.loop.create_task(self._wl_unmute_all())
            except Exception:
                pass

    def build_app(self) -> web.Application:
        """Construct the aiohttp application. Exposed for tests."""
        app = web.Application(middlewares=[self._static_cache_middleware])
        if self.mc_economy.enabled:
            self.mc_economy.register(app)
        app.router.add_get("/api/health", self.handle_health)
        app.router.add_post("/api/auth/token", self.handle_auth_token)
        app.router.add_get("/api/economy/balance/{user_id}", self.handle_balance)
        app.router.add_get("/api/economy/buffs/{user_id}", self.handle_buffs)
        app.router.add_get("/api/economy/effects/{user_id}", self.handle_effects)
        app.router.add_get("/api/economy/profile/{user_id}", self.handle_profile)
        app.router.add_get("/api/economy/achievements/{user_id}", self.handle_achievements)
        app.router.add_get("/api/economy/leaderboard", self.handle_leaderboard)
        app.router.add_get("/api/multiplayer/active", self.handle_active_multiplayer)
        app.router.add_get("/api/economy/challenge", self.handle_daily_challenge)
        app.router.add_post("/api/economy/daily", self.handle_daily)
        app.router.add_get("/api/economy/daily/{user_id}", self.handle_daily_status)
        app.router.add_get("/api/economy/gamestats", self.handle_gamestats)
        app.router.add_get("/api/music/state", self.handle_music_state)
        app.router.add_post("/api/music/control", self.handle_music_control)
        app.router.add_post("/api/music/seek", self.handle_music_seek)
        app.router.add_post("/api/music/search", self.handle_music_search)
        app.router.add_post("/api/music/queue", self.handle_music_queue)
        app.router.add_post("/api/music/queue/remove", self.handle_music_queue_remove)
        app.router.add_post("/api/music/queue/move", self.handle_music_queue_move)
        app.router.add_get("/api/radio/stations", self.handle_radio_stations)
        app.router.add_post("/api/radio/tune", self.handle_radio_tune)
        app.router.add_post("/api/radio/off", self.handle_radio_off)
        app.router.add_get("/api/shop/buffs", self.handle_shop_list)
        app.router.add_post("/api/shop/buy", self.handle_shop_buy)
        app.router.add_get("/api/shop/items", self.handle_shop_full)
        app.router.add_post("/api/shop/purchase", self.handle_shop_purchase)
        app.router.add_get("/api/inventory/{user_id}", self.handle_inventory)
        app.router.add_post("/api/inventory/use", self.handle_inventory_use)
        app.router.add_get("/api/shop/themes", self.handle_theme_list)
        app.router.add_post("/api/shop/themes/buy", self.handle_theme_buy)
        app.router.add_get("/api/lottery", self.handle_lottery_state)
        app.router.add_post("/api/lottery/buy", self.handle_lottery_buy)
        app.router.add_post("/api/casino/vice/buy", self.handle_vice_buy)
        app.router.add_post("/api/casino/alarm/pull", self.handle_alarm_pull)
        app.router.add_post("/api/casino/roadkill", self.handle_roadkill)
        app.router.add_post("/api/casino/bathroom/toss", self.handle_bathroom_toss)
        app.router.add_post("/api/strip/tip", self.handle_strip_tip)
        app.router.add_post("/api/casino/substance/buy", self.handle_substance_buy)
        app.router.add_get("/api/casino/substance/state", self.handle_substance_state)
        app.router.add_post("/api/casino/substance/item", self.handle_substance_item)
        app.router.add_post("/api/trivia/start", self.handle_trivia_start)
        app.router.add_post("/api/trivia/answer", self.handle_trivia_answer)
        app.router.add_post("/api/quests/start", self.handle_quest_start)
        app.router.add_post("/api/quests/choose", self.handle_quest_choose)
        app.router.add_get("/api/pets/mine/{user_id}", self.handle_pets_mine)
        app.router.add_get("/api/pets/bestiary", self.handle_pets_bestiary)
        app.router.add_post("/api/pets/battle", self.handle_pets_battle)
        app.router.add_get("/api/admin/whoami", self.handle_admin_whoami)
        app.router.add_get("/api/admin/audit", self.handle_admin_audit)
        app.router.add_get("/api/admin/house", self.handle_admin_house)
        app.router.add_post("/api/admin/refund", self.handle_admin_refund)
        app.router.add_get("/api/admin/health", self.handle_admin_health)
        app.router.add_post("/api/admin/aiload", self.handle_admin_aiload)
        app.router.add_get("/api/admin/games", self.handle_admin_games)
        app.router.add_post("/api/admin/games/set", self.handle_admin_games_set)
        app.router.add_post("/api/bugreport", self.handle_bugreport_submit)
        app.router.add_get("/api/admin/bugreports", self.handle_admin_bugreports)
        app.router.add_post("/api/admin/bugreports/resolve", self.handle_admin_bugreport_resolve)
        app.router.add_post("/api/admin/reset-cooldown", self.handle_admin_reset_cooldown)
        app.router.add_post("/api/admin/close-games", self.handle_admin_close_games)
        app.router.add_post("/api/admin/close-multiplayer", self.handle_admin_close_multiplayer)
        app.router.add_get("/api/economy/networth/{user_id}", self.handle_networth)
        app.router.add_get("/api/economy/portfolio/{user_id}", self.handle_portfolio)
        app.router.add_post("/api/economy/bank/deposit", self.handle_bank_deposit)
        app.router.add_post("/api/economy/bank/withdraw", self.handle_bank_withdraw)
        app.router.add_post("/api/economy/invest/stock/buy", self.handle_stock_buy)
        app.router.add_post("/api/economy/invest/stock/sell", self.handle_stock_sell)
        app.router.add_post("/api/economy/invest/bond", self.handle_bond_buy)
        app.router.add_post("/api/economy/invest/commodity/buy", self.handle_commodity_buy)
        app.router.add_post("/api/economy/invest/commodity/sell", self.handle_commodity_sell)
        app.router.add_get("/api/economy/tickers", self.handle_tickers)
        app.router.add_post("/api/drive/score", self.handle_drive_score)
        app.router.add_get("/api/drive/leaderboard", self.handle_drive_leaderboard)
        app.router.add_post("/api/games/coinflip", self.handle_coinflip)
        app.router.add_post("/api/games/xtreme/deal", self.handle_xth_deal)
        app.router.add_post("/api/games/xtreme/action", self.handle_xth_action)
        app.router.add_post("/api/games/videopoker/deal", self.handle_vp_deal)
        app.router.add_post("/api/games/videopoker/draw", self.handle_vp_draw)
        app.router.add_post("/api/games/videopoker/double", self.handle_vp_double)
        app.router.add_post("/api/games/blackjack/deal", self.handle_bj_deal)
        app.router.add_post("/api/games/blackjack/action", self.handle_bj_action)
        app.router.add_post("/api/games/slots/spin", self.handle_slots)
        app.router.add_post("/api/games/highlow/deal", self.handle_hl_deal)
        app.router.add_post("/api/games/highlow/guess", self.handle_hl_guess)
        app.router.add_get("/api/games/horserace/horses", self.handle_horses)
        app.router.add_post("/api/games/horserace/run", self.handle_horserace)
        app.router.add_post("/api/games/war/play", self.handle_war)
        app.router.add_post("/api/games/baccarat/play", self.handle_baccarat)
        app.router.add_post("/api/games/roulette/play", self.handle_roulette)
        app.router.add_post("/api/games/keno/play", self.handle_keno)
        app.router.add_post("/api/games/plinko/play", self.handle_plinko)
        app.router.add_post("/api/games/craps/roll", self.handle_craps)
        app.router.add_get("/api/games/scratch/tiers", self.handle_scratch_tiers)
        app.router.add_post("/api/games/scratch/play", self.handle_scratch)
        app.router.add_post("/api/games/mines/deal", self.handle_mines_deal)
        app.router.add_post("/api/games/mines/reveal", self.handle_mines_reveal)
        app.router.add_post("/api/games/mines/cashout", self.handle_mines_cashout)
        app.router.add_post("/api/games/wordle/state", self.handle_wordle_state)
        app.router.add_post("/api/games/wordle/guess", self.handle_wordle_guess)
        app.router.add_get("/api/games/wordle/leaderboard", self.handle_wordle_leaderboard)
        app.router.add_post("/api/games/forfeit", self.handle_game_forfeit)
        # Overwatch info (read-only proxies over the shared OverwatchAPI cache) + quiz.
        app.router.add_get("/api/overwatch/heroes", self.handle_ow_heroes)
        app.router.add_get("/api/overwatch/hero/{key}", self.handle_ow_hero)
        app.router.add_get("/api/overwatch/stats", self.handle_ow_stats)
        app.router.add_get("/api/overwatch/roles", self.handle_ow_roles)
        app.router.add_get("/api/overwatch/gamemodes", self.handle_ow_gamemodes)
        app.router.add_get("/api/overwatch/maps", self.handle_ow_maps)
        app.router.add_get("/api/overwatch/counters/{key}", self.handle_ow_counters)
        app.router.add_get("/api/overwatch/player/search", self.handle_ow_player_search)
        app.router.add_get("/api/overwatch/player/{player_id}/summary", self.handle_ow_player_summary)
        app.router.add_get("/api/overwatch/player/{player_id}/stats", self.handle_ow_player_stats)
        app.router.add_get("/api/overwatch/player/{player_id}/career", self.handle_ow_player_career)
        app.router.add_post("/api/overwatch/quiz/start", self.handle_ow_quiz_start)
        app.router.add_post("/api/overwatch/quiz/answer", self.handle_ow_quiz_answer)
        # Fortnite info (read-only proxies over Fortnite-API.com) + cosmetics quiz.
        app.router.add_get("/api/fortnite/shop", self.handle_fn_shop)
        app.router.add_get("/api/fortnite/news", self.handle_fn_news)
        app.router.add_get("/api/fortnite/map", self.handle_fn_map)
        app.router.add_post("/api/fortnite/quiz/start", self.handle_fn_quiz_start)
        app.router.add_post("/api/fortnite/quiz/answer", self.handle_fn_quiz_answer)
        app.router.add_get("/ws/poker", self.handle_poker_ws)
        app.router.add_get("/ws/xtreme", self.handle_xtreme_ws)
        app.router.add_get("/ws/trivia", self.handle_trivia_ws)
        app.router.add_get("/ws/wavelength", self.handle_wavelength_ws)
        app.router.add_get("/ws/rummy", self.handle_rummy_ws)
        app.router.add_get("/ws/cribbage", self.handle_cribbage_ws)
        app.router.add_get("/ws/risk", self.handle_risk_ws)
        app.router.add_get("/ws/derby", self.handle_derby_ws)
        app.router.add_get("/ws/pettourney", self.handle_pettourney_ws)
        app.router.add_get("/ws/liarsdice", self.handle_liarsdice_ws)
        app.router.add_get("/ws/dogbowl", self.handle_dogbowl_ws)
        app.router.add_get("/ws/orbital_golf", self.handle_orbital_golf_ws)
        app.router.add_get("/ws/theater", self.handle_theater_ws)
        app.router.add_get("/ws/battleship", self.handle_battleship_ws)
        app.router.add_get("/ws/imposter", self.handle_imposter_ws)
        app.router.add_get("/ws/codenames", self.handle_codenames_ws)
        app.router.add_get("/ws/gauntlet", self.handle_gauntlet_ws)
        app.router.add_get("/ws/wrestle", self.handle_wrestle_ws)
        app.router.add_get("/ws/royale", self.handle_royale_ws)
        app.router.add_get("/ws/marble", self.handle_marble_ws)
        app.router.add_get("/ws/apologies", self.handle_apologies_ws)
        app.router.add_get("/ws/prophunt", self.handle_prophunt_ws)
        app.router.add_get("/ws/casino_floor", self.handle_floor_ws)
        app.router.add_get("/ws/wheel", self.handle_wheel_ws)
        app.router.add_get("/ws/pokertourney", self.handle_pokertourney_ws)
        app.router.add_post("/api/games/tower/deal", self.handle_tower_deal)
        app.router.add_post("/api/games/tower/climb", self.handle_tower_climb)
        app.router.add_post("/api/games/tower/cashout", self.handle_tower_cashout)
        app.router.add_post("/api/games/2048/state", self.handle_2048_state)
        app.router.add_post("/api/games/2048/move", self.handle_2048_move)
        app.router.add_post("/api/games/solitaire/state", self.handle_sol_state)
        app.router.add_post("/api/games/solitaire/move", self.handle_sol_move)
        app.router.add_get("/api/games/solitaire/leaderboard", self.handle_sol_leaderboard)
        app.router.add_post("/api/games/crossy/score", self.handle_crossy_score)
        app.router.add_get("/api/games/crossy/leaderboard", self.handle_crossy_leaderboard)
        app.router.add_post("/api/games/aimtrainer/score", self.handle_aimtrainer_score)
        app.router.add_get("/api/games/aimtrainer/leaderboard", self.handle_aimtrainer_leaderboard)
        app.router.add_post("/api/assistant/chat", self.handle_assistant_chat)
        app.router.add_post("/api/assistant/forget", self.handle_assistant_forget)
        app.router.add_get("/api/img", self.handle_image_proxy)
        app.router.add_get("/api/version", self.handle_version)
        app.router.add_get("/api/about", self.handle_about)
        app.router.add_get("/api/steam/link", self.handle_steam_get)
        app.router.add_post("/api/steam/link", self.handle_steam_link)
        app.router.add_post("/api/steam/unlink", self.handle_steam_unlink)
        # Serve the built client from the same origin (one Cloudflare tunnel for
        # client + API) when ACTIVITY_STATIC_DIR points at activity/dist.
        if self._static_dir and os.path.isdir(self._static_dir):
            assets_dir = os.path.join(self._static_dir, "assets")
            if os.path.isdir(assets_dir):
                app.router.add_static("/assets/", assets_dir)
            # Vite copies public/ verbatim into dist/ (textures, sounds, …) but
            # those are referenced by runtime string paths (/textures/csm/*.png,
            # /sounds/*.ogg), so they bypass Vite's hashed /assets/ pipeline.
            # Without these routes the SPA fallback below answers them with
            # index.html and the fire-alarm/exit-sign/CSM textures + ambience
            # sounds silently 404 in the container (they work in `vite dev`,
            # which serves public/ directly). Register them before the fallback.
            for _pub in ("textures", "sounds"):
                _pub_dir = os.path.join(self._static_dir, _pub)
                if os.path.isdir(_pub_dir):
                    app.router.add_static(f"/{_pub}/", _pub_dir)
            app.router.add_get("/", self.handle_index)
            app.router.add_get("/{tail:.*}", self.handle_index)  # SPA fallback
        return app

    async def _client_session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession()
        return self._http

    # ── helpers ────────────────────────────────────────────────────────
    @property
    def lb(self):
        """The Leaderboard cog — the single owner of economy state."""
        return self.bot.get_cog("Leaderboard")

    @staticmethod
    def _bearer(request: web.Request) -> str:
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise web.HTTPUnauthorized(reason="Missing bearer token")
        return header[len("Bearer "):]

    async def _fetch_discord_identity(self, token: str) -> dict | None:
        """Validate a Discord access token and return its user identity.

        Calls Discord ``/oauth2/@me`` (cached briefly) and verifies the token was
        minted for *this* application, so a token for another app can't be used.
        Returns ``{"user_id": int, "username": str, "global_name": str|None}`` or
        ``None`` if the token is invalid.
        """
        now = time.time()
        cached = self._token_cache.get(token)
        if cached and cached[1] > now:
            return cached[0]

        session = await self._client_session()
        try:
            async with session.get(
                "https://discord.com/api/oauth2/@me",
                headers={"Authorization": f"Bearer {token}"},
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
        except aiohttp.ClientError:
            return None

        user = data.get("user") or {}
        app = data.get("application") or {}
        uid = user.get("id")
        if not uid:
            return None
        # Reject tokens issued for a different Discord application.
        if self._client_id and str(app.get("id")) != str(self._client_id):
            logger.warning("Rejected Discord token for foreign application %s", app.get("id"))
            return None

        identity = {
            "user_id": int(uid),
            "username": user.get("username"),
            "global_name": user.get("global_name"),
        }
        self._token_cache[token] = (identity, now + _TOKEN_CACHE_TTL)
        return identity

    async def _resolve_user(self, request: web.Request, claimed: int | None = None,
                            require_user: bool = True):
        """Authenticate a request → ``(user_id, identity, is_trusted)``.

        Two accepted credentials (consolidated architecture, plan §A):

        * The shared ``ACTIVITY_API_SECRET`` → a *trusted* server-to-server
          caller; ``user_id`` comes from ``claimed`` (path/body) and ``identity``
          is ``None`` (callers supply their own).
        * A Discord OAuth2 *access token* → verified against Discord; ``user_id``
          is derived from the token, never trusted from the client. A ``claimed``
          id that differs is rejected (403) so nobody can act for another user.

        ``require_user=False`` allows read-only endpoints (e.g. leaderboards) to
        accept a trusted secret with no specific user (returns ``user_id=None``).
        """
        token = self._bearer(request)
        if self._secret and token == self._secret:
            if claimed is None and require_user:
                raise web.HTTPBadRequest(reason="user_id required")
            return claimed, None, True

        ident = await self._fetch_discord_identity(token)
        if ident is None:
            raise web.HTTPUnauthorized(reason="Invalid Discord access token")
        uid = ident["user_id"]
        if claimed is not None and claimed != uid:
            raise web.HTTPForbidden(reason="Token does not match requested user_id")
        identity = {
            "username": ident.get("username") or self._known_name(uid) or f"user{uid}",
            "display_name": None,
            "global_name": ident.get("global_name"),
            "nickname": None,
        }
        return uid, identity, False

    def _known_name(self, uid) -> str | None:
        """Best display name the bot already knows for a user id (cache-only,
        sync). Fills the gap when activity clients don't send an identity —
        otherwise audits/leaderboards end up showing raw ids."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return None
        cached = self._name_cache.get(uid)
        if cached:
            return cached
        get_user = getattr(self.bot, "get_user", None)
        user = get_user(uid) if callable(get_user) else None
        if user is not None:
            name = getattr(user, "global_name", None) or getattr(user, "display_name", None) \
                or getattr(user, "name", None)
            if name:
                self._name_cache[uid] = str(name)
                return str(name)
        return None

    def _avatar_url(self, uid) -> str | None:
        """Best-effort Discord avatar CDN url for a uid (small size), cached.
        Returns None when the bot doesn't know the user. cdn.discordapp.com is
        first-party so it loads fine inside the Activity iframe."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return None
        cached = self._avatar_cache.get(uid)
        if cached is not None:
            return cached or None
        url = ""
        get_user = getattr(self.bot, "get_user", None)
        user = get_user(uid) if callable(get_user) else None
        if user is not None:
            try:
                av = getattr(user, "display_avatar", None)
                if av is not None:
                    url = av.with_size(64).url
            except Exception:
                url = ""
        self._avatar_cache[uid] = url
        return url or None

    def _avatars_for(self, uids) -> dict[str, str]:
        """{uid_str: avatar_url} for a set of uids, skipping unknowns. Handy for
        injecting a roster's avatars into a single WS broadcast field."""
        out: dict[str, str] = {}
        for uid in uids:
            if uid is None:
                continue
            url = self._avatar_url(uid)
            if url:
                out[str(uid)] = url
        return out

    async def _resolve_display_name(self, uid, fallback: str | None = None) -> str:
        """Async best-effort display name: cache → bot cache → Discord fetch.
        Placeholder fallbacks ("activity:<id>") are never returned verbatim."""
        name = self._known_name(uid)
        if name:
            return name
        try:
            fetch_user = getattr(self.bot, "fetch_user", None)
            user = await fetch_user(int(uid)) if callable(fetch_user) else None
        except Exception:
            user = None
        if user is not None:
            name = getattr(user, "global_name", None) or getattr(user, "name", None)
            if name:
                self._name_cache[int(uid)] = str(name)
                return str(name)
        if fallback and not str(fallback).startswith("activity:"):
            return str(fallback)
        return f"user{uid}"

    async def _clean_leaderboard_names(self, rows: list[dict]) -> list[dict]:
        """Rewrite stored usernames on leaderboard rows with the freshest
        display name the bot knows (fixes old 'activity:<id>' placeholders)."""
        for row in rows:
            try:
                row["username"] = await self._resolve_display_name(
                    row.get("user_id"), row.get("username"))
            except Exception:
                pass
        return rows

    def _require_lb(self):
        lb = self.lb
        if lb is None:
            raise web.HTTPServiceUnavailable(reason="Leaderboard cog not loaded")
        return lb

    @property
    def economy(self):
        """The Economy cog — owner of bank/bonds/investments state."""
        return self.bot.get_cog("Economy")

    def _require_economy(self):
        eco = self.economy
        if eco is None:
            raise web.HTTPServiceUnavailable(reason="Economy cog not loaded")
        return eco

    @staticmethod
    def _parse_user_id(raw) -> int:
        try:
            uid = int(raw)
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="user_id must be an integer")
        if uid <= 0:
            raise web.HTTPBadRequest(reason="user_id must be positive")
        return uid

    @staticmethod
    def _parse_game_key(raw) -> str:
        key = str(raw or "").strip().lower()
        if key not in ACTIVITY_GAME_KEYS:
            raise web.HTTPBadRequest(
                reason=f"game_key must be one of {sorted(ACTIVITY_GAME_KEYS)}"
            )
        return key

    def _identity_from(self, body: dict, uid: int) -> dict:
        """Build the user_identity dict the audit log expects. When the client
        sends no identity, resolve the real name from the bot's cache instead
        of leaking an 'activity:<id>' placeholder into audits/leaderboards."""
        ident = body.get("identity") if isinstance(body.get("identity"), dict) else {}
        return {
            "username": ident.get("username") or self._known_name(uid) or f"user{uid}",
            "display_name": ident.get("display_name"),
            "global_name": ident.get("global_name"),
            "nickname": ident.get("nickname"),
        }

    async def _read_json(self, request: web.Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            raise web.HTTPBadRequest(reason="Request body must be valid JSON")
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(reason="Request body must be a JSON object")
        return body

    def _remember(self, key: str, response: dict) -> None:
        self._idempotency[key] = response
        while len(self._idempotency) > _IDEMPOTENCY_CACHE_MAX:
            self._idempotency.popitem(last=False)

    # ── handlers ───────────────────────────────────────────────────────
    async def handle_health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "service": "activity-economy-api"})

    def _compute_client_version(self) -> dict:
        """Identify the currently-deployed client build.

        Derived from the served ``index.html`` (which references Vite's
        content-hashed asset filenames, so any client change rewrites it).
        ``version`` is a short content hash; ``built_at`` is the file's mtime as
        an ISO-8601 UTC string. Cached by mtime so a poll is a cheap ``stat``.
        Returns ``{"version": "dev", "built_at": None}`` when no built client is
        being served (e.g. local mock dev, where Vite serves the client).
        """
        import datetime
        import hashlib

        if not (self._static_dir and os.path.isdir(self._static_dir)):
            return {"version": "dev", "built_at": None}
        index_path = os.path.join(self._static_dir, "index.html")
        try:
            mtime = os.path.getmtime(index_path)
        except OSError:
            return {"version": "dev", "built_at": None}
        cached = self._client_version_cache
        if cached is not None and cached[0] == mtime:
            return cached[1]
        try:
            with open(index_path, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()[:12]
        except OSError:
            return {"version": "dev", "built_at": None}
        built_at = datetime.datetime.fromtimestamp(
            mtime, datetime.timezone.utc
        ).isoformat()
        info = {"version": digest, "built_at": built_at}
        self._client_version_cache = (mtime, info)
        return info

    async def handle_version(self, request: web.Request) -> web.Response:
        """Report the deployed client build so a running client can detect when
        it's stale and prompt the user to refresh. Unauthenticated — it exposes
        only a build hash and timestamp."""
        return web.json_response(self._compute_client_version())

    async def handle_about(self, request: web.Request) -> web.Response:
        """Public "About the Bot" snapshot: bot version, lines of code, Python
        version, and uptime. Unauthenticated and visible to everyone — it exposes
        only non-sensitive build/host facts (no balances, ids, or secrets).

        Version + LOC come from the shared build stamp (utils.build_meta), so the
        numbers here are identical to the !loc / !host commands."""
        import datetime
        import platform

        from utils.build_meta import format_version, get_loc, get_version_info

        version_info = get_version_info()
        loc = get_loc()

        lb = self.bot.get_cog("Leaderboard")
        uptime = None
        loaded_at = getattr(lb, "_cog_loaded_at", None) if lb else None
        if loaded_at is not None:
            uptime = int(
                (datetime.datetime.now(datetime.timezone.utc) - loaded_at).total_seconds()
            )

        return web.json_response({
            "version": format_version(),
            "commit": version_info.get("commit"),
            "branch": version_info.get("branch"),
            "built_at": version_info.get("built_at"),
            "loc": {
                "total": loc.get("total", 0),
                "files": loc.get("files", 0),
                "by_language": loc.get("by_language", {}),
            },
            "python": platform.python_version(),
            "uptime_seconds": uptime,
        })

    async def handle_index(self, request: web.Request) -> web.Response:
        """Serve the SPA entrypoint (index.html) for any non-API route.

        **Never cached.** `index.html` is the only unhashed file we serve, and it
        names the hashed bundles by filename. A redeploy replaces those (Vite
        wipes dist/assets), so a client holding a cached index.html asks for
        chunks that no longer exist and boots into a blank frame. aiohttp sends
        no Cache-Control of its own, which leaves browsers and Discord's activity
        proxy free to heuristically cache it off Last-Modified — exactly the
        window in which "Update available → Refresh" lands on a dead build."""
        if not self._static_dir:
            raise web.HTTPNotFound()
        resp = web.FileResponse(os.path.join(self._static_dir, "index.html"))
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
        return resp

    @staticmethod
    @web.middleware
    async def _static_cache_middleware(request: web.Request, handler):
        """Cache the CONTENT-HASHED bundles hard, and nothing else.

        Files under /assets/ carry a content hash in the name, so they're safe to
        pin for a year — a new build is a new filename. Everything unhashed
        (index.html, /textures/, /sounds/) keeps whatever the handler set, which
        for index.html is no-store."""
        resp = await handler(request)
        if request.path.startswith("/assets/") and "Cache-Control" not in resp.headers:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp

    async def handle_auth_token(self, request: web.Request) -> web.Response:
        """Exchange a Discord OAuth2 ``code`` for an ``access_token``.

        The Activity client (iframe) calls this with the short-lived ``code`` it
        got from ``discordSdk.commands.authorize``. The client secret stays here
        on the bot, never in the browser. The browser then uses the returned
        token with ``authenticate()`` and on subsequent API calls.
        """
        if not (self._client_id and self._client_secret):
            raise web.HTTPServiceUnavailable(
                reason="DISCORD_CLIENT_ID / DISCORD_CLIENT_SECRET not configured"
            )
        body = await self._read_json(request)
        code = body.get("code")
        if not code:
            raise web.HTTPBadRequest(reason="Missing OAuth2 code")

        session = await self._client_session()
        async with session.post(
            "https://discord.com/api/oauth2/token",
            data={
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "authorization_code",
                "code": code,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ) as resp:
            if resp.status != 200:
                detail = await resp.text()
                logger.warning("Discord token exchange failed (%s): %s", resp.status, detail)
                raise web.HTTPBadGateway(reason="Discord token exchange failed")
            token = await resp.json()
        # Return only the access token to the browser — not the refresh token.
        return web.json_response({"access_token": token.get("access_token")})

    async def handle_balance(self, request: web.Request) -> web.Response:
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        stats = await lb.server_leaderboard.get_user_stats(uid)
        return web.json_response({
            "user_id": uid,
            "currency": stats.get("currency", 0),
            "social_score": stats.get("social_score", 0),
            "total_gambling_transactions": stats.get("total_gambling_transactions", 0),
        })

    async def handle_buffs(self, request: web.Request) -> web.Response:
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        buffs = await lb.server_leaderboard.get_buffs(uid)
        multiplier, sources = await lb.server_leaderboard.get_winnings_multiplier(uid)
        return web.json_response({
            "user_id": uid,
            "buffs": buffs,
            "winnings_multiplier": multiplier,
            "multiplier_sources": sources,
        })

    async def handle_effects(self, request: web.Request) -> web.Response:
        """Read-only list of the player's active powerups / multipliers / penalties.

        Pure read — unlike /buffs it does NOT call get_winnings_multiplier (which
        would consume an active curse). Powers the Home-screen effects panel.
        """
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        buffs = await lb.server_leaderboard.get_buffs(uid)
        stats = await lb.server_leaderboard.get_user_stats(uid)
        now = time.time()

        def active(key: str) -> bool:
            return float(buffs.get(key, 0) or 0) > now

        effects: list[dict] = []
        if active("luck_charm_expires_at"):
            effects.append({"emoji": "🍀", "label": "Luck Charm", "detail": "+10% winnings", "kind": "positive", "expires_at": buffs["luck_charm_expires_at"]})
        if active("immunity_expires_at"):
            effects.append({"emoji": "🛡️", "label": "Immunity", "detail": "blocks the next curse/heist", "kind": "positive", "expires_at": buffs["immunity_expires_at"]})
        if active("curse_expires_at"):
            effects.append({"emoji": "☠️", "label": "Curse", "detail": "next win is voided", "kind": "negative", "expires_at": buffs["curse_expires_at"]})
        if active("flair_expires_at"):
            effects.append({"emoji": "✨", "label": "Flair", "detail": str(buffs.get("flair_text", "")), "kind": "neutral", "expires_at": buffs["flair_expires_at"]})
        if active("echo_expires_at"):
            effects.append({"emoji": "📣", "label": "Echo", "detail": "", "kind": "neutral", "expires_at": buffs["echo_expires_at"]})
        if active("trigger_expires_at"):
            effects.append({"emoji": "🎯", "label": f"Trigger: {buffs.get('trigger_keyword', '')}", "detail": "", "kind": "neutral", "expires_at": buffs["trigger_expires_at"]})
        if active("bounty_expires_at"):
            effects.append({"emoji": "🏹", "label": "Bounty placed", "detail": f"pot {int(buffs.get('bounty_pot', 0) or 0):,}", "kind": "neutral", "expires_at": buffs["bounty_expires_at"]})
        if int(buffs.get("loan_owed", 0) or 0) > 0:
            effects.append({"emoji": "💸", "label": "Loan owed", "detail": f"{int(buffs['loan_owed']):,} Bucks", "kind": "negative", "expires_at": buffs.get("loan_due_at", 0)})
        if buffs.get("activity_double_pending"):
            effects.append({"emoji": "⏩", "label": "2× next activity tick", "detail": "", "kind": "positive"})
        if buffs.get("lotto_boost_pending"):
            effects.append({"emoji": "🎟️", "label": "10× next lotto ticket", "detail": "", "kind": "positive"})
        if int(buffs.get("activity_extend_bonus", 0) or 0) > 0:
            effects.append({"emoji": "🎮", "label": "Activity cap boosted", "detail": f"+{int(buffs['activity_extend_bonus']):,}", "kind": "positive"})
        if stats.get("social_score", 0) < 0:
            effects.append({"emoji": "📉", "label": "Negative social score", "detail": "reduced winnings", "kind": "negative"})

        return web.json_response({"user_id": uid, "effects": effects})

    async def handle_profile(self, request: web.Request) -> web.Response:
        """Full player profile: balance, RPG, achievements count, net worth, title."""
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        stats = await lb.server_leaderboard.get_user_stats(uid)
        rpg = await lb.server_leaderboard.get_rpg_stats(uid)
        unlocked = await lb.achievement_mgr.get_unlocked(uid)
        title = await lb.achievement_mgr.get_selected_title(uid)
        eco = self.economy
        net_worth = await eco.compute_user_net_worth(uid) if eco else stats.get("currency", 0)
        level = int(rpg.get("level", 1))
        # Currency-leaderboard rank (best-effort; small server scale).
        rank = None
        rank_total = None
        try:
            full = await lb.server_leaderboard.get_social_score_leaderboard(10_000, "currency")
            rank_total = len(full)
            for i, r in enumerate(full):
                if int(r.get("user_id", -1)) == int(uid):
                    rank = i + 1
                    break
        except Exception:
            pass
        return web.json_response({
            "user_id": uid,
            "avatar": self._avatar_url(uid),
            "rank": rank,
            "rank_total": rank_total,
            "currency": stats.get("currency", 0),
            "social_score": stats.get("social_score", 0),
            "voice_minutes": stats.get("voice_minutes", 0),
            "heard_messages": stats.get("heard_messages", 0),
            "total_gambling_transactions": stats.get("total_gambling_transactions", 0),
            "net_worth": net_worth,
            "title": title,
            "achievements_unlocked": len(unlocked),
            "rpg": {
                "level": level, "xp": int(rpg.get("xp", 0)), "xp_to_next": level * 100,
                "strength": rpg.get("strength", 0), "agility": rpg.get("agility", 0),
                "intelligence": rpg.get("intelligence", 0), "luck": rpg.get("luck", 0),
                "degenerate": rpg.get("degenerate", 0),
            },
            "game_stats": stats.get("game_stats", {}),
        })

    async def handle_achievements(self, request: web.Request) -> web.Response:
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        unlocked = set(await lb.achievement_mgr.get_unlocked(uid))
        title = await lb.achievement_mgr.get_selected_title(uid)
        items = [
            {"id": a["id"], "name": a["name"], "emoji": a["emoji"],
             "description": a["description"], "unlocked": a["id"] in unlocked}
            for a in ACHIEVEMENTS
        ]
        return web.json_response({
            "title": title, "unlocked_count": len(unlocked), "total": len(ACHIEVEMENTS),
            "achievements": items,
        })

    async def handle_leaderboard(self, request: web.Request) -> web.Response:
        """Top players by currency (default) or social score. Resolves names via the bot."""
        await self._resolve_user(request, None, require_user=False)
        lb = self._require_lb()
        sort_by = request.query.get("sort_by", "currency")
        try:
            limit = int(request.query.get("limit", "15"))
        except ValueError:
            limit = 15
        rows = await lb.server_leaderboard.get_social_score_leaderboard(limit, sort_by)
        get_user = getattr(self.bot, "get_user", None)
        for r in rows:
            u = get_user(r["user_id"]) if get_user else None
            r["name"] = getattr(u, "display_name", None) or getattr(u, "name", None) or f"Player {r['user_id']}"
            r["avatar"] = self._avatar_url(r["user_id"])
        return web.json_response({"sort_by": sort_by, "leaderboard": rows})

    async def handle_active_multiplayer(self, request: web.Request) -> web.Response:
        """Live snapshot of which multiplayer rooms have players right now, for
        the Home 'Now Playing' strip. Public info only (counts + phase)."""
        await self._resolve_user(request, None, require_user=False)
        games: list[dict] = []

        def entry(key, title, emoji, players, spectators, phase, *, spectatable):
            if players <= 0:
                return
            games.append({
                "key": key, "title": title, "emoji": emoji,
                "players": players, "spectators": spectators,
                "phase": phase, "spectatable": spectatable,
            })

        # Wavelength — persistent table.
        wl = self.wl_table
        entry("wavelength", "Wavelength", "🌈", len(wl.players),
              len(self.wl_spectators), wl.state, spectatable=True)

        # Room-based party games.
        if self.imp_room is not None:
            r = self.imp_room
            entry("imposter", "Imposter", "🕵️", len(r["seats"]),
                  len(r.get("spectators") or {}),
                  r["game"].state_for("")["state"], spectatable=True)
        if self.risk_room is not None:
            r = self.risk_room
            phase = "lobby" if r["game"] is None else r["game"].state_for("")["phase"]
            entry("risk", "Risk", "🗺️", len(r["seats"]),
                  len(r.get("spectators") or {}), phase, spectatable=True)
        if self.royale_room is not None:
            r = self.royale_room
            phase = "lobby" if r["game"] is None else r["game"].phase
            entry("royale", "Bucks Royale", "🔫", len(r["seats"]),
                  len(r.get("spectators") or {}), phase, spectatable=True)
        if self.prophunt_room is not None:
            r = self.prophunt_room
            phase = "lobby" if r["game"] is None else r["game"].phase
            entry("prophunt", "Hide & Hunt", "🎭", len(r["seats"]),
                  len(r.get("spectators") or {}), phase, spectatable=True)
        if self.floor_room is not None:
            # Walkable casino floor — everyone present is an active "player".
            entry("casino_experience", "Casino Experience", "🎲",
                  len(self.floor_room["conns"]), 0, "live", spectatable=False)
        if self.gt_room is not None:
            r = self.gt_room
            entry("gauntlet", "The Gauntlet", "🎪", len(r["seats"]),
                  len(r.get("spectators") or {}),
                  r["game"].state_for("")["phase"], spectatable=False)
        if self.cn_room is not None:
            r = self.cn_room
            entry("codenames", "Codenames", "🔤", len(r["seats"]),
                  len(r.get("spectators") or {}),
                  r["game"].state_for("")["phase"], spectatable=False)
        if self.ap_room is not None:
            r = self.ap_room
            phase = "lobby" if r["game"].phase == "waiting" else r["game"].phase
            entry("apologies", "Apologies", "🎯", len(r["seats"]), 0,
                  phase, spectatable=False)

        # Busiest first.
        games.sort(key=lambda g: -(g["players"] + g["spectators"]))
        return web.json_response({"games": games})

    # Challenge games that have a playable Activity screen (same key as the tile).
    _CHALLENGE_PLAYABLE = frozenset({
        "roulette", "slots", "coinflip", "war", "baccarat",
        "keno", "plinko", "scratch", "craps", "horserace",
    })

    async def handle_daily_challenge(self, request: web.Request) -> web.Response:
        """Today's featured daily-challenge game (1.25x win bonus) for the Home
        banner. `screen` is the Activity tile key if it's playable here, else
        None (some challenge games are chat-only)."""
        await self._resolve_user(request, None, require_user=False)
        game = self._todays_challenge_game()
        if not game:
            return web.json_response({"game": None})
        from utils.GameMgmt import KNOWN_GAMES
        return web.json_response({
            "game": game,
            "display": KNOWN_GAMES.get(game, game.replace("_", " ").title()),
            "boost": 1.25,
            "screen": game if game in self._CHALLENGE_PLAYABLE else None,
        })

    async def handle_daily(self, request: web.Request) -> web.Response:
        """Claim the daily reward (RPG luck applies). Once per reset window."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        from utils.rpg_stats import luck_bonus_multiplier, get_effective_stat
        rpg = await lb.server_leaderboard.get_rpg_stats(uid)
        luck = get_effective_stat(rpg, "luck", rpg.get("perks", []))
        result = await lb.server_leaderboard.claim_daily(uid, luck_multiplier=luck_bonus_multiplier(luck))
        return web.json_response(result)

    async def handle_daily_status(self, request: web.Request) -> web.Response:
        """Read-only: is the daily reward claimable, and seconds to next reset."""
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        return web.json_response(await lb.server_leaderboard.get_daily_status(uid))

    # ── RPG Quests (procedural CYOA, no LLM) ────────────────────────────
    def _quest_node_payload(self, uid: int) -> dict:
        g = self.quest_games[uid]
        node = g["quest"]["nodes"][g["node"]]
        choices = []
        for c in node.get("choices", []):
            req = None
            locked = False
            if "req_stat" in c:
                req = {"stat": c["req_stat"], "val": c["req_val"]}
                locked = g["stats"].get(c["req_stat"], 0) < c["req_val"]
            choices.append({"label": c["label"], "next_node": c["next_node"], "req": req, "locked": locked})
        return {"node": g["node"], "text": node["text"], "choices": choices, "stats": g["stats"]}

    async def handle_quest_start(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()

        stats = await lb.server_leaderboard.get_user_stats(uid)
        tier = get_social_tier(stats.get("social_score", 0))
        cd = await lb.server_leaderboard.check_and_set_quest_cooldown(uid, cooldown_reduction=tier["cooldown_reduction"])
        if cd.get("on_cooldown"):
            return web.json_response({"success": False, "on_cooldown": True, "remaining_seconds": int(cd.get("remaining_seconds", 0))})

        quest = generate_quest("q")["q"]
        rpg = await lb.server_leaderboard.get_rpg_stats(uid)
        perks = rpg.get("perks", [])
        eff = {s: get_effective_stat(rpg, s, perks) for s in ("strength", "agility", "intelligence", "luck", "degenerate")}
        self.quest_games[uid] = {"quest": quest, "node": "start", "is_evil": False, "identity": identity or {"username": self._known_name(uid) or f"user{uid}"}, "stats": eff, "perks": perks}
        return web.json_response({"success": True, "title": quest["title"], **self._quest_node_payload(uid)})

    async def handle_quest_choose(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        g = self.quest_games.get(uid)
        if not g:
            raise web.HTTPBadRequest(reason="No active quest")
        nxt = str(body.get("next_node"))
        cur = g["quest"]["nodes"][g["node"]]
        choice = next((c for c in cur.get("choices", []) if c["next_node"] == nxt), None)
        if not choice:
            raise web.HTTPBadRequest(reason="Invalid choice")
        if "req_stat" in choice and g["stats"].get(choice["req_stat"], 0) < choice["req_val"]:
            raise web.HTTPBadRequest(reason=f"Requires {choice['req_stat']} {choice['req_val']}")
        if choice.get("req_stat") == "degenerate":
            g["is_evil"] = True

        g["node"] = nxt
        node = g["quest"]["nodes"][nxt]
        if node.get("choices"):
            return web.json_response({"success": True, **self._quest_node_payload(uid)})
        result = await self._resolve_quest(uid, node)
        return web.json_response({"success": True, "node": nxt, "text": node["text"], "choices": [], "result": result})

    async def _resolve_quest(self, uid: int, node: dict) -> dict:
        lb = self._require_lb()
        g = self.quest_games[uid]
        xp = int(node.get("xp_reward", 0))
        item = node.get("item_reward")
        if item == "null":
            item = None
        is_punishment = xp < 0
        is_evil = g["is_evil"]
        perks = g["perks"]

        modified_abs = apply_quest_reward_modifiers(abs(xp), is_evil, is_punishment, perks)
        stats = await lb.server_leaderboard.get_user_stats(uid)
        balance_before = stats.get("currency", 0)
        if xp > 0:
            delta = modified_abs
            await lb.server_leaderboard.modify_currency(uid, delta)
        elif xp < 0:
            delta = max(-modified_abs, -balance_before)
            if delta:
                await lb.server_leaderboard.modify_currency(uid, delta, allow_negative=True)
        else:
            delta = 0
        balance_after = balance_before + delta

        await lb.server_leaderboard.record_game_result(uid, "quest", not is_punishment)
        audit = await lb._record_audited_transaction(
            user_id=uid, user_identity=g["identity"], game_key="quest",
            amount_delta=delta, balance_before=balance_before, balance_after=balance_after,
            outcome=f"{'loss' if is_punishment else 'win'}_{g['node']}",
        )
        base_xp = max(abs(xp) // 10, 10) if is_punishment else max(xp, 10)
        rpg_xp = apply_xp_modifiers(base_xp, perks)
        rpg_result = await lb.server_leaderboard.award_rpg_xp(uid, rpg_xp)
        if is_evil and "obsessive" in perks:
            await lb.server_leaderboard.modify_rpg_stat(uid, "degenerate", 1)
        item_name = None
        if item:
            await lb.server_leaderboard.modify_inventory(uid, f"rpg_{item.lower().replace(' ', '_')}", 1)
            item_name = item.replace("_", " ").title()

        self.quest_games.pop(uid, None)
        return {
            "outcome": "loss" if is_punishment else "win",
            "bucks_delta": delta, "rpg_xp": rpg_xp, "is_evil": is_evil, "item": item_name,
            "leveled_up": rpg_result.get("leveled_up", False), "new_level": rpg_result.get("new_level"),
            "new_balance": balance_after, "audit_id": audit.get("audit_id"),
        }

    # ── Admin (audit log + refunds) — strictly admin-gated ──────────────
    async def _require_admin(self, request: web.Request, claimed: int | None):
        """Resolve the caller and ensure they're a bot admin. Returns (uid, lb)."""
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        if not lb._is_admin_user(uid):
            raise web.HTTPForbidden(reason="Admins only")
        return uid, lb

    async def handle_admin_whoami(self, request: web.Request) -> web.Response:
        """Whether the caller is an admin (client uses this to show the Admin tile)."""
        as_user = request.query.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user else None
        uid, _, _ = await self._resolve_user(request, claimed)
        return web.json_response({"user_id": uid, "is_admin": bool(self._require_lb()._is_admin_user(uid))})

    async def handle_admin_audit(self, request: web.Request) -> web.Response:
        as_user = request.query.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user else None
        _, lb = await self._require_admin(request, claimed)
        try:
            limit = int(request.query.get("limit", "25"))
        except ValueError:
            limit = 25
        uf = request.query.get("user_id")
        entries = await lb.gambling_audit.get_recent_entries(
            limit=limit,
            user_id=int(uf) if uf and uf.isdigit() else None,
            game_filter=request.query.get("game"),
            outcome_filter=request.query.get("outcome"),
            status_filter=request.query.get("status"),
        )
        return web.json_response({"entries": entries})

    async def handle_admin_house(self, request: web.Request) -> web.Response:
        as_user = request.query.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user else None
        _, lb = await self._require_admin(request, claimed)
        return web.json_response(await lb.gambling_audit.get_house_profit())

    async def handle_admin_health(self, request: web.Request) -> web.Response:
        """Service-health snapshot for the admin Service Health page: API status,
        host/system info (mirrors the !host command), Ollama LLM status, and a
        count of in-flight activity games."""
        import datetime
        import platform
        import socket

        as_user = request.query.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user else None
        _, lb = await self._require_admin(request, claimed)

        from utils.llm import check_model_loaded, check_ollama_health
        ollama_ok = await check_ollama_health()
        model_loaded = await check_model_loaded() if ollama_ok else None

        loaded_at = getattr(lb, "_cog_loaded_at", None)
        uptime = None
        if loaded_at is not None:
            uptime = int((datetime.datetime.now(datetime.timezone.utc) - loaded_at).total_seconds())

        from utils.build_meta import format_version
        commit = format_version()

        vc = self._voice_client()
        return web.json_response({
            "api_ok": True,
            "commit": commit,
            "hostname": socket.gethostname(),
            "docker": bool(lb._is_docker()),
            "os": platform.platform(),
            "python": platform.python_version(),
            "uptime_seconds": uptime,
            "host_ram": lb._get_host_ram(),
            "ollama": {"healthy": bool(ollama_ok), "model_loaded": model_loaded},
            "music_connected": bool(vc and vc.is_connected()),
            "active_games": {
                "blackjack": len(self.bj_games),
                "mines": len(self.mines_games),
                "highlow": len(self.hl_games),
                "videopoker": len(self.vp_games),
                "xtreme_solo": len(self.xth_games),
                "poker_seats": len(self.poker_conns),
                "xtreme_table_seats": len(self.xt_conns),
                "quests": len(self.quest_games),
            },
        })

    async def handle_admin_aiload(self, request: web.Request) -> web.Response:
        """Pre-load the Ollama model into memory (mirrors the !aiload action)."""
        body = await self._read_json(request)
        as_user = body.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user is not None else None
        await self._require_admin(request, claimed)
        from utils.llm import load_model
        ok = await load_model()
        return web.json_response({"success": bool(ok)})

    async def handle_admin_games(self, request: web.Request) -> web.Response:
        """List every known game with its display name + enabled state (mirrors !gamemgmt)."""
        as_user = request.query.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user else None
        _, lb = await self._require_admin(request, claimed)
        from utils.GameMgmt import KNOWN_GAMES
        states = lb.game_mgmt.get_all_states()
        games = [
            {"key": k, "name": v, "enabled": bool(states.get(k, True)),
             "activity": k.startswith("visual") or k in ("drivingsim",)}
            for k, v in KNOWN_GAMES.items()
        ]
        return web.json_response({"games": games})

    async def handle_admin_games_set(self, request: web.Request) -> web.Response:
        """Enable/disable a game via GameMgmt."""
        body = await self._read_json(request)
        as_user = body.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user is not None else None
        _, lb = await self._require_admin(request, claimed)
        res = await lb.game_mgmt.set_enabled(str(body.get("game", "")), bool(body.get("enabled")))
        return web.json_response(res, status=200 if res.get("success") else 400)

    # ── Bug reports ──────────────────────────────────────────────────────
    async def handle_bugreport_submit(self, request: web.Request) -> web.Response:
        """Submit a bug report. Any authenticated user may file one."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        text = str(body.get("text", "")).strip()
        if not text:
            raise web.HTTPBadRequest(reason="text required")
        username = (identity or {}).get("username") if identity else body.get("name")
        entry = await self.bug_reports.add(
            user_id=uid, username=username, text=text, context=body.get("context"),
        )
        logger.info("Activity bug report %s from %s (%s)", entry["id"], username, uid)
        return web.json_response({"success": True, "id": entry["id"]})

    async def handle_admin_bugreports(self, request: web.Request) -> web.Response:
        """List recent bug reports (admin)."""
        as_user = request.query.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user else None
        await self._require_admin(request, claimed)
        try:
            limit = int(request.query.get("limit", "50"))
        except ValueError:
            limit = 50
        return web.json_response({"reports": await self.bug_reports.recent(limit)})

    async def handle_admin_bugreport_resolve(self, request: web.Request) -> web.Response:
        """Mark a bug report resolved/unresolved (admin)."""
        body = await self._read_json(request)
        as_user = body.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user is not None else None
        await self._require_admin(request, claimed)
        res = await self.bug_reports.set_resolved(str(body.get("id", "")), bool(body.get("resolved", True)))
        return web.json_response(res, status=200 if res.get("success") else 404)

    # ── Admin management: cooldowns + force-close games ──────────────────
    async def handle_admin_reset_cooldown(self, request: web.Request) -> web.Response:
        """Reset a cooldown for one user (scope=user) or everyone (scope=all).
        Kinds: daily / quest / transfer / dispatch."""
        body = await self._read_json(request)
        as_user = body.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user is not None else None
        _, lb = await self._require_admin(request, claimed)
        kind = str(body.get("kind", ""))
        scope = str(body.get("scope", "user"))
        sl = lb.server_leaderboard
        if scope == "all":
            if kind not in ("daily", "quest", "transfer", "dispatch", "rpgquest"):
                raise web.HTTPBadRequest(reason="unknown cooldown")
            count = await sl.reset_all_cooldowns_for_key(kind)
            return web.json_response({"success": True, "scope": "all", "kind": kind, "affected": count})
        target = self._parse_user_id(body.get("target_id"))
        if target is None:
            raise web.HTTPBadRequest(reason="target_id required for per-user reset")
        res = await sl.reset_cooldown(target, kind)
        return web.json_response({**res, "scope": "user", "user_id": target},
                                 status=200 if res.get("success") else 400)

    async def handle_admin_close_games(self, request: web.Request) -> web.Response:
        """Force-close stuck single-player activity games, refunding the held
        stake (settle as a push) and clearing the hand. Targets one user
        (user_id) or every active hand when no user_id is given."""
        body = await self._read_json(request)
        as_user = body.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user is not None else None
        await self._require_admin(request, claimed)
        target = self._parse_user_id(body.get("target_id")) if body.get("target_id") is not None else None
        closed = []
        async with self._txn_lock:
            for game_name, (attr, game_key) in self._FORFEITABLE_GAMES.items():
                games = getattr(self, attr)
                uids = [target] if target is not None else list(games.keys())
                for uid in uids:
                    entry = games.get(uid)
                    if not entry:
                        continue
                    committed = self._forfeit_committed(game_name, entry)
                    nb, aid, _ = await self._settle_simple(uid, entry["identity"], game_key, 0, committed, record=False, apply_buffs=False)
                    games.pop(uid, None)
                    closed.append({"game": game_name, "user_id": uid, "refunded": committed, "audit_id": aid})
        return web.json_response({"success": True, "closed": closed})

    async def handle_admin_close_multiplayer(self, request: web.Request) -> web.Response:
        """Force-close every stuck multiplayer / open-table WS game (poker,
        xtreme, trivia, wavelength, rummy, cribbage, risk, derby, pet tourney,
        liars dice, battleship, imposter, codenames, gauntlet, poker tourney).

        Unlike the single-player close above, these tables manage their own
        money. Rather than re-implement (and risk double-paying) 15 bespoke
        settlements, we close each live connection and let that game's own
        settle-on-disconnect ``finally`` refund/forfeit exactly as a normal
        leave would. Tables left *orphaned* (state lingering with no live
        connection — the usual "stuck" case) are reset to free the slot, which
        is money-safe because there is nobody left to refund.
        """
        body = await self._read_json(request)
        as_user = body.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user is not None else None
        await self._require_admin(request, claimed)
        result = await self._kill_all_multiplayer()
        return web.json_response({"success": True, **result})

    # Room-attribute games: state lives in self.<attr>, a dict with a
    # "conns" pid -> {ws, ...} map (or None when idle).
    _MP_ROOM_GAMES = (
        ("poker tourney", "tour_lock", "tour_room"),
        ("gauntlet",      "gt_lock",   "gt_room"),
        ("wrestling",     "wrestle_lock", "wrestle_room"),
        ("bucks royale",  "royale_lock", "royale_room"),
        ("hide & hunt",   "prophunt_lock", "prophunt_room"),
        ("imposter",      "imp_lock",  "imp_room"),
        ("codenames",     "cn_lock",   "cn_room"),
        ("apologies",     "ap_lock",   "ap_room"),
        ("liars dice",    "ld_lock",   "ld_room"),
        ("battleship",    "bs_lock",   "bs_room"),
        ("cribbage",      "cb_lock",   "cb_room"),
        ("risk",          "risk_lock", "risk_room"),
        ("derby",         "derby_lock", "derby_room"),
        ("pet tourney",   "pt_lock",   "pt_room"),
    )

    async def _kill_all_multiplayer(self) -> dict:
        report: list[dict] = []
        for label, lock_attr, room_attr in self._MP_ROOM_GAMES:
            await self._mp_kill_room(label, getattr(self, lock_attr), room_attr, report)
        await self._mp_kill_rummy(report)
        # Global single-table games keep their own conn maps.
        await self._mp_kill_conns("poker", self.poker_lock,
                                  lambda: self.poker_conns, self._reset_if_orphan_poker, report)
        await self._mp_kill_conns("xtreme holdem", self.xt_lock,
                                  lambda: self.xt_conns, self._reset_if_orphan_xtreme, report)
        await self._mp_kill_conns("trivia", self.trivia_lock,
                                  lambda: self.trivia_table["seats"], self._reset_if_orphan_trivia, report)
        await self._mp_kill_conns("wavelength", self.wl_lock,
                                  lambda: self.wl_conns, self._reset_if_orphan_wavelength, report)
        return {
            "report": report,
            "connections_closed": sum(r.get("connections", 0) for r in report),
            "tables_reset": sum(1 for r in report if r["action"] == "reset_orphan"),
        }

    async def _mp_kill_room(self, label: str, lock, room_attr: str, report: list) -> None:
        """Close a room-attribute game. Live conns are closed so the handler's
        finally settles; an orphan (no live conn) is dropped to free the slot.
        Sockets are closed OUTSIDE the lock so each finally can re-acquire it."""
        async with lock:
            room = getattr(self, room_attr, None)
            if not room:
                return
            ws_list = [c["ws"] for c in list(room.get("conns", {}).values()) if c.get("ws") is not None]
            if not ws_list:
                setattr(self, room_attr, None)
                report.append({"game": label, "action": "reset_orphan", "connections": 0})
                return
        for w in ws_list:
            try:
                await w.close()
            except Exception:
                pass
        report.append({"game": label, "action": "closed", "connections": len(ws_list)})

    async def _mp_kill_conns(self, label: str, lock, conns_getter, orphan_reset, report: list) -> None:
        async with lock:
            ws_list = [c["ws"] for c in list(conns_getter().values()) if c.get("ws") is not None]
            if not ws_list:
                if orphan_reset():
                    report.append({"game": label, "action": "reset_orphan", "connections": 0})
                return
        for w in ws_list:
            try:
                await w.close()
            except Exception:
                pass
        report.append({"game": label, "action": "closed", "connections": len(ws_list)})

    @staticmethod
    async def _mp_reconnect(conns: dict, uid: int, ws) -> str | None:
        """If this Discord user already holds a seat in `conns`, rebind their
        connection to the new socket (closing the stale one) and return their
        existing pid; otherwise return None so the caller seats a fresh player.

        Every WS game stores conns as pid -> {"ws", "uid", ...}. Reusing the
        existing pid preserves the seat/score/queue slot keyed by it, so a
        reconnecting player can't create a duplicate seat or be charged a
        second stake. Callers must pair this with `_mp_conn_owned` in their
        disconnect handler."""
        existing = next((p for p, c in conns.items() if c.get("uid") == uid), None)
        if existing is None:
            return None
        old = conns[existing].get("ws")
        if old is not None and old is not ws:
            try:
                await old.close()
            except Exception:
                pass
        conns[existing]["ws"] = ws
        return existing

    async def _mp_charge_unpaid(self, seats, stake: int, *, validate=None) -> dict:
        """Collect `stake` from every seat that returned to the lobby unpaid
        (used by the return-to-lobby replay flow). `seats` is any iterable of
        seat dicts carrying uid/name/paid; AI seats (is_ai) are skipped. If
        `validate` is given it is called first and any truthy return aborts
        with that error before charging anyone. Rolls back fully on the first
        insufficient balance, so a rejected start never leaves a player
        partially charged. Returns {ok, charged} or {ok:False, error}.
        Marks charged seats paid=True; the caller updates the pot/pool."""
        lb = self.lb
        if lb is None:
            return {"ok": False, "error": "Economy unavailable."}
        unpaid = [s for s in seats if not s.get("paid") and not s.get("is_ai")]
        if not unpaid:
            return {"ok": True, "charged": 0}
        if validate is not None:
            err = validate()
            if err:
                return {"ok": False, "error": err}
        charged: list = []
        for s in unpaid:
            d = await lb.server_leaderboard.modify_currency(s["uid"], -stake, allow_negative=False)
            if not d.get("success"):
                for cs in charged:
                    await lb.server_leaderboard.modify_currency(cs["uid"], stake)
                return {"ok": False, "error": f"{s.get('name', 'A player')} can't cover the {stake} stake."}
            charged.append(s)
        for s in charged:
            s["paid"] = True
        return {"ok": True, "charged": len(charged)}

    async def _mp_rematch_2p(self, room, make_game) -> dict:
        """One-click rematch for a 2-player ante game that auto-starts on the
        second join (battleship, cribbage). Re-collects the stake from both
        connected seats (rolling back on failure) and deals a fresh game via
        `make_game(seats)`."""
        lb = self.lb
        if not room or lb is None:
            return {"ok": False, "error": "Unavailable."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the game first."}
        if len(room["conns"]) < 2:
            return {"ok": False, "error": "Both players must be here to play again."}
        charged = []
        for conn in list(room["conns"].values()):
            d = await lb.server_leaderboard.modify_currency(conn["uid"], -room["stake"], allow_negative=False)
            if not d.get("success"):
                for uid in charged:
                    await lb.server_leaderboard.modify_currency(uid, room["stake"])
                return {"ok": False, "error": f"{conn['name']} can't cover the stake."}
            charged.append(conn["uid"])
        # Build the fresh game BEFORE mutating room state, so a deal-time
        # exception rolls back the charges rather than leaving both players
        # debited with a half-reset room.
        seats = {cpid: {"uid": c["uid"], "name": c["name"], "paid": True}
                 for cpid, c in room["conns"].items()}
        try:
            game = make_game(seats)
        except Exception:
            for uid in charged:
                await lb.server_leaderboard.modify_currency(uid, room["stake"])
            logger.exception("2-player rematch deal failed")
            return {"ok": False, "error": "Couldn't start a new game — refunded."}
        room["seats"] = seats
        room["pot"] = room["stake"] * len(seats)
        room["settled"] = False
        room["settle_info"] = {}
        room["game"] = game
        return {"ok": True}

    async def _party_collect_buyins(self, room, *, validate=None) -> dict:
        """Charge the stake from any unpaid seat in an ante-pot room and add it
        to the pot. Handles both dict (pid->seat) and list seat collections."""
        seats = room["seats"].values() if isinstance(room["seats"], dict) else room["seats"]
        res = await self._mp_charge_unpaid(seats, room["stake"], validate=validate)
        if res.get("ok"):
            room["pot"] = room.get("pot", 0) + room["stake"] * res["charged"]
        return res

    @staticmethod
    def _mp_conn_owned(conns: dict, pid, ws) -> bool:
        """True if `pid`'s live connection is still this socket. A reconnect
        that took over the pid repoints the conn at a different ws, so the
        stale socket's disconnect handler must skip teardown/forfeit/refund."""
        return pid is not None and conns.get(pid, {}).get("ws") is ws

    async def _mp_kill_rummy(self, report: list) -> None:
        async with self.gr_lock:
            ws_list, orphan_ids = [], []
            for rid, room in list(self.gr_rooms.items()):
                conns = [c["ws"] for c in list(room.get("conns", {}).values()) if c.get("ws") is not None]
                if conns:
                    ws_list.extend(conns)
                else:
                    orphan_ids.append(rid)
            for rid in orphan_ids:
                self.gr_rooms.pop(rid, None)
        for w in ws_list:
            try:
                await w.close()
            except Exception:
                pass
        if ws_list:
            report.append({"game": "rummy", "action": "closed", "connections": len(ws_list)})
        if orphan_ids:
            report.append({"game": "rummy", "action": "reset_orphan", "connections": 0})

    def _reset_if_orphan_poker(self) -> bool:
        if self.poker_conns or not getattr(self.poker_table, "players", None):
            return False
        self.poker_table = PokerTable()
        self.poker_conns = {}
        return True

    def _reset_if_orphan_xtreme(self) -> bool:
        if self.xt_conns or not getattr(self.xt_table, "players", None):
            return False
        self.xt_table = XtremeTable()
        self.xt_conns = {}
        return True

    def _reset_if_orphan_wavelength(self) -> bool:
        if self.wl_conns or not getattr(self.wl_table, "players", None):
            return False
        self.wl_table = WavelengthTable()
        self.wl_conns = {}
        return True

    def _reset_if_orphan_trivia(self) -> bool:
        t = self.trivia_table
        if t["seats"] or t.get("state") == "waiting":
            return False
        self.trivia_table = {"seats": {}, "state": "waiting", "q": None, "answers": {}, "round": 0, "last": None}
        return True

    async def handle_admin_refund(self, request: web.Request) -> web.Response:
        """Reverse a refundable audited transaction by ID (mirrors the !refund command)."""
        body = await self._read_json(request)
        as_user = body.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user is not None else None
        admin_uid, lb = await self._require_admin(request, claimed)

        normalized = lb._normalize_audit_id(str(body.get("audit_id", "")))
        if normalized is None:
            raise web.HTTPBadRequest(reason="Invalid audit ID (expected 8 hex chars)")
        reason = (str(body["reason"]).strip()[:500]) if body.get("reason") else None

        claim = await lb.gambling_audit.claim_refund_target(normalized, admin_uid)
        if not claim.get("success"):
            return web.json_response({"success": False, "reason": claim.get("reason", "claim_failed")}, status=409)

        entry = claim["entry"]
        target_user_id = int(entry.get("user_id", 0))
        refund_delta = -int(entry.get("amount_delta", 0))
        block = lb._refund_block_reason(entry, refund_delta)
        if block:
            await lb.gambling_audit.release_refund_claim(normalized, admin_uid)
            return web.json_response({"success": False, "reason": block}, status=400)

        identity = lb._get_audit_identity_from_entry(entry)
        try:
            bal = await lb.server_leaderboard.modify_currency(target_user_id, refund_delta)
            if not bal.get("success"):
                await lb.gambling_audit.release_refund_claim(normalized, admin_uid)
                return web.json_response({"success": False, "reason": bal.get("reason", "reversal_failed")}, status=400)
            refund_audit = await lb._record_audited_transaction(
                user_id=target_user_id, user_identity=identity, game_key="admin_refund",
                amount_delta=refund_delta, balance_before=bal["previous_balance"],
                balance_after=bal["new_balance"], outcome="refund_reversal",
            )
            fin = await lb.gambling_audit.finalize_refund_invalidation(
                normalized, admin_user_id=admin_uid, refund_audit_id=refund_audit["audit_id"], reason=reason,
            )
            if not fin.get("success"):
                return web.json_response({"success": False, "reason": "reversed_but_not_finalized; manual review"}, status=500)
        except Exception:
            logger.exception("Activity admin refund failed")
            return web.json_response({"success": False, "reason": "refund_error"}, status=500)

        return web.json_response({
            "success": True, "audit_id": normalized, "refund_audit_id": refund_audit["audit_id"],
            "target_user_id": target_user_id, "refunded_delta": refund_delta,
            "new_balance": bal["new_balance"],
        })

    # ── Pets (view + PvE) ────────────────────────────────────────────────
    def _require_pets(self):
        pc = self.bot.get_cog("Pets")
        if pc is None:
            raise web.HTTPServiceUnavailable(reason="Pets cog not loaded")
        return pc

    async def handle_pets_mine(self, request: web.Request) -> web.Response:
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        pc = self._require_pets()
        ud = pc._get_user_data(uid)
        pets = []
        for p in ud.get("pets", []):
            sp = SPECIES.get(p["species_id"], {})
            pets.append({
                "pet_id": p["pet_id"], "name": p.get("nickname") or sp.get("name", "???"),
                "emoji": sp.get("emoji", "🐾"), "type": sp.get("type", "normal"),
                "level": p["level"], "xp": p.get("xp", 0), "xp_to_next": p.get("xp_to_next", 0),
                "stats": p["stats"], "is_active": p.get("is_active", False),
                "is_shiny": p.get("is_shiny", False), "wins": p.get("wins", 0), "losses": p.get("losses", 0),
            })
        return web.json_response({"active_pet_id": ud.get("active_pet_id"), "pets": pets})

    async def handle_pets_bestiary(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        species = [
            {"id": sid, "name": sp["name"], "emoji": sp.get("emoji", "🐾"), "type": sp["type"],
             "rarity": sp.get("rarity", "common"), "base_stats": sp["base_stats"],
             "description": sp.get("description", "")}
            for sid, sp in SPECIES.items()
        ]
        return web.json_response({"species": species})

    async def handle_pets_battle(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        pc = self._require_pets()
        lb = self._require_lb()

        async with self._txn_lock:
            ud = pc._get_user_data(uid)
            active = pc._get_active_pet(ud)
            if not active:
                return web.json_response({"success": False, "reason": "No active pet — adopt/select one in the bot first."}, status=400)
            pc._check_daily_reset(ud)
            if ud.get("daily_pve_count", 0) >= PVE_DAILY_LIMIT:
                return web.json_response({"success": False, "reason": "Daily battle limit reached."}, status=429)

            # Build a wild opponent near the player's level.
            sid = random.choice(list(SPECIES.keys()))
            npc = create_pet_instance(0, sid)
            npc["level"] = max(1, active["level"] + random.randint(-1, 1))
            recalculate_stats(npc)

            res = pet_simulate(active, npc)
            won = res["winner"] == "a"
            ud["daily_pve_count"] = ud.get("daily_pve_count", 0) + 1

            reward = 0
            pet_xp = 0
            leveled = False
            if won:
                active["wins"] = active.get("wins", 0) + 1
                pet_xp = 40 + random.randint(0, 20)
                leveled = award_xp(active, pet_xp).get("level_ups", 0) > 0
                reward = 200 + 15 * npc["level"]
            else:
                active["losses"] = active.get("losses", 0) + 1
            pc._save_data()

            audit_id = None
            if reward > 0:
                credit = await lb.server_leaderboard.modify_currency(uid, reward)
                new_balance = credit["new_balance"]
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity or {"username": self._known_name(uid) or f"user{uid}"},
                    game_key="pets", amount_delta=reward,
                    balance_before=credit["previous_balance"], balance_after=credit["new_balance"], outcome="win",
                )
                audit_id = audit.get("audit_id")
            else:
                stats = await lb.server_leaderboard.get_user_stats(uid)
                new_balance = stats.get("currency", 0)

            return web.json_response({
                "success": True, "won": won, "log": res["log"],
                "you": {"name": res["a_name"], "emoji": res["a_emoji"], "level": active["level"],
                        "xp": active.get("xp", 0), "xp_to_next": active.get("xp_to_next", 0), "leveled_up": leveled},
                "npc": {"name": res["b_name"], "emoji": res["b_emoji"], "level": npc["level"]},
                "reward": reward, "pet_xp": pet_xp, "new_balance": new_balance, "audit_id": audit_id,
            })

    async def handle_gamestats(self, request: web.Request) -> web.Response:
        """Gambling stats summary, scoped to you or the whole server, over a date range."""
        as_user = request.query.get("as_user")
        claimed = self._parse_user_id(as_user) if as_user else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        scope = request.query.get("scope", "self")
        rng = request.query.get("range", "week")
        spans = {"today": 86400, "week": 7 * 86400, "month": 30 * 86400, "all": 0}
        since = 0.0 if rng == "all" else time.time() - spans.get(rng, 7 * 86400)
        entries = await lb.gambling_audit.get_entries_since(
            since, user_id=(uid if scope == "self" else None)
        )
        summary = lb._summarize_audit_entries(entries)
        return web.json_response({"scope": scope, "range": rng, "summary": summary})

    # ── Buff shop ────────────────────────────────────────────────────────
    async def handle_shop_list(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        items = [{"id": k, "name": v["name"], "cost": v["cost"], "desc": v["desc"], "target": v["target"]} for k, v in BUFF_SHOP.items()]
        return web.json_response({"items": items})

    async def handle_shop_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        item = BUFF_SHOP.get(str(body.get("item")))
        if not item:
            raise web.HTTPBadRequest(reason="Unknown item")
        target_uid = uid
        if item["target"]:
            try:
                target_uid = int(body.get("target_user_id"))
            except (TypeError, ValueError):
                raise web.HTTPBadRequest(reason="This item needs a target_user_id")

        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -item["cost"], allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            if "duration" in item:
                await lb.server_leaderboard.set_buff(target_uid, **{item["field"]: time.time() + item["duration"]})
            else:
                await lb.server_leaderboard.set_buff(target_uid, **{item["field"]: item.get("value", True)})
            audit = await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="shop", amount_delta=-item["cost"],
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"], outcome="purchase",
            )
            return web.json_response({"success": True, "item": item["name"], "new_balance": deduct["new_balance"], "audit_id": audit.get("audit_id"), "target_user_id": target_uid})

    # ── Full shop (browse + buy into inventory; `use` non-buff items via bot) ─
    async def handle_shop_full(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        from cogs.leaderboard import SHOP_ITEMS
        items = [{"id": k, "name": v.get("name", k), "cost": v.get("cost", 0), "desc": v.get("desc", "")} for k, v in SHOP_ITEMS.items()]
        return web.json_response({"items": items})

    async def handle_shop_purchase(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        from cogs.leaderboard import SHOP_ITEMS
        it = SHOP_ITEMS.get(str(body.get("item")))
        if not it:
            raise web.HTTPBadRequest(reason="Unknown item")
        try:
            qty = int(body.get("qty", 1))
        except (TypeError, ValueError):
            qty = 1
        if qty <= 0:
            raise web.HTTPBadRequest(reason="qty must be positive")

        async with self._txn_lock:
            cost = it["cost"] * qty
            deduct = await lb.server_leaderboard.modify_currency(uid, -cost, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            await lb.server_leaderboard.modify_inventory(uid, str(body.get("item")), qty)
            audit = await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="shop", amount_delta=-cost,
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"], outcome="purchase",
            )
            return web.json_response({"success": True, "item": it.get("name"), "qty": qty, "new_balance": deduct["new_balance"], "audit_id": audit.get("audit_id")})

    async def handle_inventory(self, request: web.Request) -> web.Response:
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        stats = await lb.server_leaderboard.get_user_stats(uid)
        inv = stats.get("inventory", {}) or {}
        from cogs.leaderboard import SHOP_ITEMS

        def _name(k: str) -> str:
            if k in THEME_ITEMS:
                return THEME_ITEMS[k]["name"]
            return SHOP_ITEMS.get(k, {}).get("name", k)

        items = [{"id": k, "count": c, "name": _name(k)} for k, c in inv.items() if c > 0]
        return web.json_response({"inventory": items})

    async def handle_inventory_use(self, request: web.Request) -> web.Response:
        """Use a self-contained buff item from inventory. Other items must be used
        via the bot's !use (they need Discord context like @-targets/renames)."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        item = str(body.get("item", ""))
        spec = BUFF_SHOP.get(item)
        if not spec:
            return web.json_response({"success": False, "reason": "Use this item with the bot's !use command (needs Discord context)."})
        target_uid = uid
        if spec["target"]:
            try:
                target_uid = int(body.get("target_user_id"))
            except (TypeError, ValueError):
                raise web.HTTPBadRequest(reason="This item needs a target_user_id")

        async with self._txn_lock:
            consume = await lb.server_leaderboard.modify_inventory(uid, item, -1)
            if not consume.get("success"):
                return web.json_response({"success": False, "reason": "You don't own that item."}, status=400)
            if "duration" in spec:
                await lb.server_leaderboard.set_buff(target_uid, **{spec["field"]: time.time() + spec["duration"]})
            else:
                await lb.server_leaderboard.set_buff(target_uid, **{spec["field"]: spec.get("value", True)})
            return web.json_response({"success": True, "used": spec["name"], "target_user_id": target_uid})

    # ── Premium animated themes (permanent one-time unlocks) ──────────────
    async def handle_theme_list(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        items = [
            {"id": k, "name": v["name"], "cost": v["cost"], "desc": v["desc"], "kind": "theme"}
            for k, v in THEME_ITEMS.items()
        ]
        return web.json_response({"items": items})

    async def handle_theme_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        item_id = str(body.get("item"))
        item = THEME_ITEMS.get(item_id)
        if not item:
            raise web.HTTPBadRequest(reason="Unknown theme")

        async with self._txn_lock:
            # Reject if already owned (permanent one-time unlock).
            stats = await lb.server_leaderboard.get_user_stats(uid)
            if int((stats.get("inventory", {}) or {}).get(item_id, 0)) > 0:
                return web.json_response({"success": False, "reason": "already owned"}, status=409)
            deduct = await lb.server_leaderboard.modify_currency(uid, -item["cost"], allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            await lb.server_leaderboard.modify_inventory(uid, item_id, 1)
            audit = await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="shop", amount_delta=-item["cost"],
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"],
                outcome=f"purchase_{item_id}",
            )
            return web.json_response({
                "success": True, "item": item["name"], "id": item_id,
                "new_balance": deduct["new_balance"], "audit_id": audit.get("audit_id"),
            })

    # ── Lottery ──────────────────────────────────────────────────────────
    def _require_lottery(self):
        lc = self.bot.get_cog("Lottery")
        if lc is None:
            raise web.HTTPServiceUnavailable(reason="Lottery cog not loaded")
        return lc

    async def handle_lottery_state(self, request: web.Request) -> web.Response:
        claimed = None
        as_user = request.query.get("as_user")
        if as_user:
            claimed = self._parse_user_id(as_user)
        uid, _, _ = await self._resolve_user(request, claimed)
        lc = self._require_lottery()
        tickets = lc.data.get("tickets", [])
        my_rows = [t for t in tickets if int(t.get("user_id", 0)) == uid]
        mine = [t["number"] for t in my_rows]
        my_free = sum(1 for t in my_rows if t.get("free"))

        # Next draw time, from the scheduled tasks loop (8 PM ET nightly).
        next_draw = None
        try:
            loop = getattr(lc, "daily_draw", None)
            ni = loop.next_iteration if loop is not None else None
            if ni is not None:
                next_draw = ni.timestamp()
        except Exception:
            next_draw = None

        draw_display = ""
        # Size of the Quick Pick number space — the client derives the real
        # odds from it. It replaces `win_roll_range`, which shipped a dead
        # legacy constant the client turned into odds up to 3,333x too good.
        number_space = 100000
        must_win_rollovers = 10
        try:
            from cogs.lottery import DRAW_TIME_DISPLAY, LOTTERY_NUMBER_SPACE
            from utils.constants import LOTTERY_MUST_WIN_ROLLOVERS
            draw_display = DRAW_TIME_DISPLAY
            number_space = LOTTERY_NUMBER_SPACE
            must_win_rollovers = LOTTERY_MUST_WIN_ROLLOVERS
        except Exception:
            pass

        # Is the player's 10× lotto boost armed?
        boost = False
        try:
            lb = self.lb
            if lb is not None:
                buffs = await lb.server_leaderboard.get_buffs(uid)
                boost = bool(buffs.get("lotto_boost_pending"))
        except Exception:
            boost = False

        must_win = False
        try:
            must_win = bool(lc.is_must_win())
        except Exception:
            must_win = False

        # Half-price Sun/Mon + Free Ticket Sunday, so the client can badge them.
        try:
            promo = lc.promo_state()
        except Exception:
            logger.warning("Could not read lottery promo state", exc_info=True)
            promo = {}

        return web.json_response({
            "pot": lc.data.get("pot", 0),
            # Effective (post-promo) price — what a ticket actually costs now.
            "ticket_price": promo.get("ticket_price", lc.data.get("ticket_price", 100)),
            "base_ticket_price": promo.get("base_ticket_price", lc.data.get("ticket_price", 100)),
            "discount_active": bool(promo.get("discount_active")),
            "discount_pct": int(promo.get("discount_pct", 0)),
            "free_ticket_draw": bool(promo.get("free_ticket_draw")),
            "free_ticket_granted": bool(promo.get("free_ticket_granted")),
            "next_free_ticket_date": promo.get("next_free_ticket_date"),
            "my_tickets": mine[:50], "my_count": len(mine), "my_free_count": my_free,
            "total_tickets": len(tickets),
            "next_draw": next_draw, "draw_display": draw_display,
            "number_space": number_space, "lotto_boost": boost,
            # Ticket width, the nightly per-player cap, and the consolation
            # table all ship from here so the client can't drift out of step
            # with the server about what a ticket looks like or what it pays.
            "digits": LOTTERY_DIGITS,
            "max_tickets": LOTTERY_MAX_TICKETS_PER_DRAW,
            "my_allowance": max(0, LOTTERY_MAX_TICKETS_PER_DRAW - len(mine)),
            "consolation_prizes": {str(d): m for d, m in sorted(LOTTERY_CONSOLATION_PRIZES.items())},
            "must_win": must_win,
            "rollover_count": int(lc.data.get("rollover_count", 0)),
            "must_win_rollovers": must_win_rollovers,
        })

    async def handle_lottery_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        lc = self._require_lottery()
        try:
            amount = int(body.get("amount", 1))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="amount must be an integer")
        if amount <= 0:
            raise web.HTTPBadRequest(reason="amount must be positive")

        async with self._txn_lock:
            # The 10x boost decides how many picks this order issues, and the
            # nightly cap is on picks issued — so both are resolved BEFORE any
            # money moves. Same rule and same order as !buyticket.
            buffs = await lb.server_leaderboard.get_buffs(uid)
            boost_armed = bool(buffs.get("lotto_boost_pending"))
            mult = 10 if boost_armed else 1
            picks = amount * mult

            allowance = lc._ticket_allowance(uid)
            if picks > allowance:
                return web.json_response({
                    "success": False,
                    "reason": (
                        f"Nightly cap is {LOTTERY_MAX_TICKETS_PER_DRAW:,} tickets per player — "
                        f"you can be issued {allowance:,} more tonight"
                        + (" (your 10× multiplier is armed)." if boost_armed else ".")
                    ),
                    "max_tickets": LOTTERY_MAX_TICKETS_PER_DRAW,
                    "allowance": allowance,
                }, status=409)

            # Promo-aware: half price on Sunday/Monday, same as !buyticket.
            unit_price = lc.current_ticket_price()
            cost = unit_price * amount
            deduct = await lb.server_leaderboard.modify_currency(uid, -cost, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="lottery", amount_delta=-cost,
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"], outcome=f"purchase_ticket_x{amount}",
            )
            if boost_armed:
                await lb.server_leaderboard.set_buff(uid, lotto_boost_pending=False)
            else:
                picks = amount
            # The multiplier buys DISTINCT numbers. Ten copies of one number
            # have the same jackpot chance as one, and the draw dedupes exact
            # winners by user — duplicating only boosted the consolation prizes,
            # not the thing the shop copy promises. Delegated to the cog so the
            # width and the sampling live in exactly one place.
            numbers = lc._quick_picks(picks)
            for num in numbers:
                lc.data["tickets"].append({"user_id": uid, "number": num})
            lc.data["pot"] += cost
            lc.save_data()
            return web.json_response({
                "success": True, "tickets": numbers, "ticket_multiplier": mult,
                "pot": lc.data["pot"], "new_balance": deduct["new_balance"],
                "unit_price": unit_price, "cost": cost,
            })

    # ── Casino "vices" (bar drinks + dealer drugs) ───────────────────────
    # Server-authoritative catalogue: a purchase debits Bucks and applies a
    # small, stacking, decaying "vice luck" buff (layered into the winnings
    # multiplier). Screen FX + animations are purely client-side cosmetics.
    _VICE_LUCK_CAP = 1.20        # total combined vice luck never exceeds +20%
    _VICE_MAX_DURATION = 420     # and never lasts more than 7 minutes
    _VICE_CATALOG = {
        # drinks (bar) — key: (name, kind, price, luck_pct, duration_s)
        "lager":   {"name": "Cold Lager",      "kind": "drink", "price": 500,   "luck_pct": 2,  "duration": 150},
        "ipa":     {"name": "Hazy IPA",        "kind": "drink", "price": 1500,  "luck_pct": 4,  "duration": 180},
        "stout":   {"name": "Midnight Stout",  "kind": "drink", "price": 3000,  "luck_pct": 6,  "duration": 180},
        "martini": {"name": "Dirty Martini",   "kind": "drink", "price": 6000,  "luck_pct": 8,  "duration": 150},
        "house":   {"name": "House Special",   "kind": "drink", "price": 10000, "luck_pct": 10, "duration": 150},
        # drugs (dealer)
        "joint":   {"name": "Joint",           "kind": "drug",  "price": 2000,  "luck_pct": 3,  "duration": 210},
        "shrooms": {"name": "Magic Shrooms",   "kind": "drug",  "price": 7000,  "luck_pct": 7,  "duration": 180},
        "powder":  {"name": "White Powder",    "kind": "drug",  "price": 14000, "luck_pct": 10, "duration": 120},
        "tab":     {"name": "Acid Tab",        "kind": "drug",  "price": 22000, "luck_pct": 12, "duration": 150},
        # strip-club private dance (no luck buff — purely the cover charge for a nude
        # private dance; debits via the same audited vice flow)
        "lapdance": {"name": "Nude Private Dance", "kind": "drink", "price": 200, "luck_pct": 0, "duration": 0},
        # strip-club "finish" cover charges (no luck buff — same audited vice flow)
        "spill_inside": {"name": "Inside Finish", "kind": "drink", "price": 500, "luck_pct": 0, "duration": 0},
        "hookup": {"name": "Private Hookup", "kind": "drink", "price": 500, "luck_pct": 0, "duration": 0},
    }

    async def handle_vice_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        item = self._VICE_CATALOG.get(str(body.get("item", "")))
        if not item:
            raise web.HTTPBadRequest(reason="unknown item")
        key = str(body.get("item"))

        async with self._txn_lock:
            cost = item["price"]
            deduct = await lb.server_leaderboard.modify_currency(uid, -cost, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="vice", amount_delta=-cost,
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"],
                outcome=f"buy_{key}",
            )
            now = time.time()
            buffs = await lb.server_leaderboard.get_buffs(uid)
            active = buffs.get("vice_luck_expires_at", 0.0) > now
            cur = float(buffs.get("vice_luck_mult", 1.0)) if active else 1.0
            new_mult = min(self._VICE_LUCK_CAP, cur * (1.0 + item["luck_pct"] / 100.0))
            base = max(buffs.get("vice_luck_expires_at", 0.0), now) if active else now
            new_expiry = min(base + item["duration"], now + self._VICE_MAX_DURATION)
            await lb.server_leaderboard.set_buff(
                uid, vice_luck_mult=new_mult, vice_luck_expires_at=new_expiry,
            )
            return web.json_response({
                "success": True, "new_balance": deduct["new_balance"],
                "item": key, "kind": item["kind"], "name": item["name"],
                "luck_pct": item["luck_pct"], "duration": item["duration"],
                "vice_luck_mult": round(new_mult, 3),
                "vice_luck_remaining": int(new_expiry - now),
            })

    # ── Fire alarm (the casino-floor pull stations) ──────────────────────
    _ALARM_FINE = 500

    async def handle_alarm_pull(self, request: web.Request) -> web.Response:
        """Pull a fire-alarm station: a flat fine that may take the balance
        negative (it's a penalty, not a wager). Logged under the non-gambling
        ``fire_alarm`` key so it never counts toward house profit."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        fine = self._ALARM_FINE
        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -fine, allow_negative=True)
            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="fire_alarm", amount_delta=-fine,
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"],
                outcome="pull",
            )
            return web.json_response({"success": True, "new_balance": deduct["new_balance"], "fine": fine})

    _ROADKILL_FINE = 5000

    async def handle_roadkill(self, request: web.Request) -> web.Response:
        """Player got run over by an NPC car on the strip: a flat mandatory fine
        that may take the balance negative (a penalty, not a wager). Logged under the
        non-gambling ``roadkill`` key so it never counts toward house profit."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        fine = self._ROADKILL_FINE
        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -fine, allow_negative=True)
            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="roadkill", amount_delta=-fine,
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"],
                outcome="hit",
            )
            return web.json_response({"success": True, "new_balance": deduct["new_balance"], "fine": fine})

    _TOSS_PRIZE = 25          # Bucks for a clean paper-towel swish
    _TOSS_COOLDOWN = 900.0    # ...at most once every 15 minutes per user (anti-farm)

    async def handle_bathroom_toss(self, request: web.Request) -> web.Response:
        """Award the tiny first-shot paper-towel-toss prize. Rate-limited per user
        so it can't be farmed, and logged under the non-gambling ``bathroom_toss``
        key so it never counts toward house profit. Trust the swish: it's 25 Bucks
        on a cooldown, not worth a server-side physics re-sim."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        async with self._txn_lock:
            now = time.time()
            last = self._toss_reward_at.get(uid, 0.0)
            wait = self._TOSS_COOLDOWN - (now - last)
            if wait > 0:
                return web.json_response({
                    "success": False,
                    "reason": f"Nice shot! Come back in {int(wait // 60) + 1} min for another reward.",
                    "cooldown": int(wait),
                })
            self._toss_reward_at[uid] = now
            credit = await lb.server_leaderboard.modify_currency(uid, self._TOSS_PRIZE)
            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="bathroom_toss",
                amount_delta=self._TOSS_PRIZE,
                balance_before=credit["previous_balance"], balance_after=credit["new_balance"],
                outcome="swish",
            )
            return web.json_response({
                "success": True, "awarded": self._TOSS_PRIZE, "new_balance": credit["new_balance"],
            })

    # ── Strip-club crowd tips ────────────────────────────────────────────
    _STRIP_TIP_COOLDOWN = 40.0   # at most one crowd tip every 40s per user (anti-farm)
    _STRIP_TIP_MIN = 500         # Bucks at minimum hype
    _STRIP_TIP_MAX = 5000        # Bucks when the crowd goes wild

    async def handle_strip_tip(self, request: web.Request) -> web.Response:
        """The watching crowd tips the patron for a hot open-floor show. Server caps the
        amount by a client-sent hype level (0..1) and rate-limits per user so it can't be
        farmed. Logged under the non-gambling ``strip_tip`` key (never counts as house profit)."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            hype = max(0.0, min(1.0, float(body.get("hype", 0.0))))
        except (TypeError, ValueError):
            hype = 0.0
        async with self._txn_lock:
            now = time.time()
            wait = self._STRIP_TIP_COOLDOWN - (now - self._strip_tip_at.get(uid, 0.0))
            if wait > 0:
                return web.json_response({"success": False, "reason": "cooldown", "cooldown": int(wait), "awarded": 0})
            self._strip_tip_at[uid] = now
            amount = int(self._STRIP_TIP_MIN + hype * (self._STRIP_TIP_MAX - self._STRIP_TIP_MIN))
            credit = await lb.server_leaderboard.modify_currency(uid, amount)
            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="strip_tip", amount_delta=amount,
                balance_before=credit["previous_balance"], balance_after=credit["new_balance"],
                outcome="tip",
            )
            return web.json_response({"success": True, "awarded": amount, "new_balance": credit["new_balance"]})

    _SUBSTANCE_HEAT_SECURITY = 0.80  # heat above this triggers security warning
    _SUBSTANCE_MEDBAY_SECS = 60      # time in medbay after OD (seconds)
    _SUBSTANCE_OD_LOSS_PCT = 0.15    # % of wallet lost on OD
    _SUBSTANCE_OD_LOSS_MIN = 500
    _SUBSTANCE_OD_LOSS_MAX = 100_000
    _SUBSTANCE_HEAT_DECAY  = 0.004   # heat decays per second (passive)
    _SUBSTANCE_ADDIC_DECAY = 1.0     # addiction decays 1 pt/hour when clean (per poll)
    _SUBSTANCE_INTOX_DECAY = 0.0008  # intox_load decays per second as substances expire

    _SUBSTANCE_CATALOG: dict = {
        # ── Named substances (dealer) ──────────────────────────────────────
        "neon_dust": {
            "name": "Neon Dust", "kind": "substance",
            "price": 8_000, "rarity": "common", "heat": 0.06,
            "onset": 5, "duration": 180, "comedown": 60,
            "tolerance_gain": 0.12, "addiction_rate": 18, "od_load": 0.18,
            "odds_mod": 0.05, "payout_mult": 1.0,
        },
        "voidcap": {
            "name": "Voidcap", "kind": "substance",
            "price": 18_000, "rarity": "uncommon", "heat": 0.10,
            "onset": 8, "duration": 150, "comedown": 30,
            "tolerance_gain": 0.08, "addiction_rate": 10, "od_load": 0.35,
            "odds_mod": 0.0, "payout_mult": 1.6, "chaos": True,
        },
        "mirrorshine": {
            "name": "Mirrorshine", "kind": "substance",
            "price": 12_000, "rarity": "uncommon", "heat": 0.07,
            "onset": 4, "duration": 120, "comedown": 45,
            "tolerance_gain": 0.15, "addiction_rate": 22, "od_load": 0.22,
            "odds_mod": 0.03, "payout_mult": 1.0,
        },
        "gravity_syrup": {
            "name": "Gravity Syrup", "kind": "substance",
            "price": 10_000, "rarity": "common", "heat": 0.06,
            "onset": 6, "duration": 200, "comedown": 40,
            "tolerance_gain": 0.09, "addiction_rate": 12, "od_load": 0.20,
            "odds_mod": 0.0, "payout_mult": 1.0,
        },
        "static": {
            "name": "Static", "kind": "substance",
            "price": 15_000, "rarity": "uncommon", "heat": 0.12,
            "onset": 2, "duration": 90, "comedown": 20,
            "tolerance_gain": 0.20, "addiction_rate": 28, "od_load": 0.45,
            "odds_mod": 0.04, "payout_mult": 1.0,
        },
        "honeyrot": {
            "name": "Honeyrot", "kind": "substance",
            "price": 9_000, "rarity": "common", "heat": 0.04,
            "onset": 10, "duration": 240, "comedown": 90,
            "tolerance_gain": 0.06, "addiction_rate": 14, "od_load": 0.15,
            "odds_mod": 0.02, "payout_mult": 1.0, "economy_drain_pm": 200,
        },
        "phantom": {
            "name": "Phantom", "kind": "substance",
            "price": 22_000, "rarity": "rare", "heat": 0.14,
            "onset": 8, "duration": 160, "comedown": 30,
            "tolerance_gain": 0.10, "addiction_rate": 16, "od_load": 0.28,
            "odds_mod": 0.06, "payout_mult": 1.0, "skip_rake": True,
        },
        "lucky_sevens": {
            "name": "Lucky Sevens", "kind": "substance",
            "price": 6_000, "rarity": "common", "heat": 0.04,
            "onset": 1, "duration": 60, "comedown": 90,
            "tolerance_gain": 0.25, "addiction_rate": 8, "od_load": 0.12,
            "odds_mod": 0.15, "payout_mult": 1.0, "comedown_odds_mod": -0.20,
        },
        "chrome_mist": {
            "name": "Chrome Mist", "kind": "substance",
            "price": 14_000, "rarity": "uncommon", "heat": 0.08,
            "onset": 3, "duration": 130, "comedown": 25,
            "tolerance_gain": 0.30, "addiction_rate": 9, "od_load": 0.20,
            "odds_mod": 0.07, "payout_mult": 1.0,
        },
        "ascendant": {
            "name": "Ascendant (The Whale)", "kind": "substance",
            "price": 100_000, "rarity": "legendary", "heat": 0.30,
            "onset": 15, "duration": 90, "comedown": 120,
            "tolerance_gain": 0.05, "addiction_rate": 35, "od_load": 0.90,
            "odds_mod": 0.15, "payout_mult": 2.0,
        },
        # ── Buzz alcohol (bar) ─────────────────────────────────────────────
        "buzz_beer":     {"name": "Draft Beer",              "kind": "alcohol", "price": 500,    "buzz_add": 0.12, "luck_pct": 1,  "od_load": 0.10},
        "buzz_cocktail": {"name": "House Cocktail",          "kind": "alcohol", "price": 3_000,  "buzz_add": 0.22, "luck_pct": 3,  "od_load": 0.18},
        "buzz_topshelf": {"name": "Top-Shelf Pour",          "kind": "alcohol", "price": 8_000,  "buzz_add": 0.35, "luck_pct": 6,  "od_load": 0.28},
        "buzz_revenge":  {"name": "Bartender's Revenge",     "kind": "alcohol", "price": 20_000, "buzz_add": 0.60, "luck_pct": 10, "od_load": 0.50},
        # ── Safety items ───────────────────────────────────────────────────
        "detox_pack": {"name": "Detox Pack",       "kind": "item", "price": 50_000},
        "antidote":   {"name": "Antidote",          "kind": "item", "price": 25_000},
        "diner_food": {"name": "Greasy Diner Food", "kind": "item", "price": 2_000},
    }

    _SUBSTANCE_CHAOS_POOL = [
        "Screen flips upside-down for 5 seconds 🙃",
        "All colors invert for 8 seconds 🌈",
        "The dealer starts speaking in emoji 🃏💬",
        "Slots pay in reverse symbols for one spin ↩️",
        "Your bet is auto-doubled for the next hand 💸",
        "A phantom jackpot appears — it's not real ⚠️",
        "The casino floor goes neon green 🟩",
        "All NPCs freeze in place for 3 seconds 🧊",
        "Everyone's chip counts are briefly visible 👀",
        "Gravity reverses — the camera flips 🌀",
        "Time warps — the clock runs backwards ⏰",
        "The dealer winks at you. They never wink. 👁️",
    ]

    def _default_sub_state(self) -> dict:
        return {
            "active": {},       # {sub_id: {expires_at, comedown_until, dose_count}}
            "addiction": {},    # {sub_id: 0.0-100.0}
            "tolerance": {},    # {sub_id: 0.0-100.0}
            "intox_load": 0.0,
            "heat": 0.0,
            "antidote_charges": 0,
            "buzz": 0.0,
            "in_medbay_until": 0.0,
            "withdrawal": {},   # {sub_id: True} when withdrawal active
            "chaos_effect": None,
        }

    async def _get_sub_state(self, lb, uid: int) -> dict:
        """Load substance state from the buff store (or return a fresh default)."""
        buffs = await lb.server_leaderboard.get_buffs(uid)
        raw = buffs.get("substance_state_json")
        if not raw:
            return self._default_sub_state()
        try:
            state = json.loads(raw)
            # Back-fill any keys added in newer versions
            defaults = self._default_sub_state()
            for k, v in defaults.items():
                if k not in state:
                    state[k] = v
            return state
        except Exception:
            return self._default_sub_state()

    async def _save_sub_state(self, lb, uid: int, state: dict):
        await lb.server_leaderboard.set_buff(uid, substance_state_json=json.dumps(state))

    def _clean_sub_state(self, state: dict, now: float) -> dict:
        """Decay heat, passive intox_load, addiction, and check withdrawal."""
        elapsed = now - state.get("_last_clean", now)
        state["_last_clean"] = now

        # Heat decay (~0.4%/s)
        state["heat"] = max(0.0, state["heat"] - self._SUBSTANCE_HEAT_DECAY * elapsed)

        # Buzz decay (soaks ~3%/min naturally)
        state["buzz"] = max(0.0, state["buzz"] - 0.0005 * elapsed)

        # Intox_load decays as substances expire (approximation)
        state["intox_load"] = max(0.0, state["intox_load"] - self._SUBSTANCE_INTOX_DECAY * elapsed)

        # Addiction slow passive decay when clean (1 pt/hour)
        for sub_id, data in (state.get("active") or {}).items():
            if data.get("expires_at", 0) < now and data.get("comedown_until", 0) < now:
                # Substance fully expired — tick addiction decay
                decay = elapsed / 3600.0  # 1 pt/hr
                cur = state.get("addiction", {}).get(sub_id, 0)
                if cur > 0:
                    state.setdefault("addiction", {})[sub_id] = max(0, cur - decay)

        # Withdrawal check: addiction > 50 and clean for > 30 min
        withdrawal = {}
        for sub_id, addic in (state.get("addiction") or {}).items():
            if addic < 50:
                continue
            data = state.get("active", {}).get(sub_id)
            last_exp = data.get("expires_at", 0) if data else 0
            if now - last_exp > 1800:  # 30 min without the substance
                withdrawal[sub_id] = True
        state["withdrawal"] = withdrawal
        return state

    def _compute_substance_mults(self, state: dict, now: float) -> tuple[float, float]:
        """Return (combined_odds_mod, combined_payout_mult) from all active substances."""
        total_odds = 0.0
        total_payout = 1.0
        for sub_id, data in (state.get("active") or {}).items():
            cat = self._SUBSTANCE_CATALOG.get(sub_id)
            if not cat:
                continue
            tol_factor = max(0.0, 1.0 - state.get("tolerance", {}).get(sub_id, 0) / 100.0)
            if data.get("expires_at", 0) > now:
                total_odds += cat.get("odds_mod", 0) * tol_factor
                total_payout *= (cat.get("payout_mult", 1.0) - 1.0) * tol_factor + 1.0
            elif data.get("comedown_until", 0) > now:
                # Comedown: apply negative odds from lucky_sevens, etc.
                total_odds += cat.get("comedown_odds_mod", 0) * tol_factor
        # Buzz luck
        buzz = state.get("buzz", 0)
        if 0.1 < buzz < 0.85:
            total_odds += buzz * 0.08  # max ~+6.8% at peak buzz
        total_odds = max(-0.40, min(0.40, total_odds))  # hard cap ±40%
        total_payout = max(0.5, min(3.0, total_payout))  # hard cap
        return total_odds, total_payout

    async def handle_substance_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()

        item_id = str(body.get("item", ""))
        cat = self._SUBSTANCE_CATALOG.get(item_id)
        if not cat:
            raise web.HTTPBadRequest(reason="unknown substance")
        if cat.get("kind") == "item":
            raise web.HTTPBadRequest(reason="use /api/casino/substance/item for safety items")

        async with self._txn_lock:
            now = time.time()
            state = await self._get_sub_state(lb, uid)
            state = self._clean_sub_state(state, now)

            # Medbay check — can't buy while recovering
            if state.get("in_medbay_until", 0) > now:
                remaining = int(state["in_medbay_until"] - now)
                return web.json_response({"success": False, "reason": f"You're in the medbay. {remaining}s left."}, status=400)

            # Deduct chips
            cost = cat["price"]
            deduct = await lb.server_leaderboard.modify_currency(uid, -cost, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)

            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="substance", amount_delta=-cost,
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"],
                outcome=f"buy_{item_id}",
            )

            # Tolerance factor (reduces effect strength per dose)
            tol = state.setdefault("tolerance", {}).get(item_id, 0.0)
            tol_factor = max(0.0, 1.0 - tol / 100.0)

            # Detect mixing: count active substances (not counting the one we're about to add)
            active_count = sum(
                1 for sid, d in state.get("active", {}).items()
                if d.get("expires_at", 0) > now and sid != item_id
            )
            chaos_effect = None
            if active_count >= 1:
                # Mixing fires a chaos roll
                chaos_effect = random.choice(self._SUBSTANCE_CHAOS_POOL)

            if cat["kind"] == "alcohol":
                # Buzz drink — update buzz meter
                state["buzz"] = min(1.0, state.get("buzz", 0) + cat.get("buzz_add", 0))
                # Update vice luck for alcohol buzz
                buzz_mult = 1.0 + (cat.get("luck_pct", 0) / 100.0)
                cur_mult = float((await lb.server_leaderboard.get_buffs(uid)).get("vice_luck_mult", 1.0))
                new_mult = min(self._VICE_LUCK_CAP, cur_mult * buzz_mult)
                new_exp = min(now + 300, now + self._VICE_MAX_DURATION)
                await lb.server_leaderboard.set_buff(uid, vice_luck_mult=new_mult, vice_luck_expires_at=new_exp)
                # Blackout check: buzz > 1.0
                blackout = False
                if state["buzz"] >= 1.0:
                    state["buzz"] = 0.0
                    chip_loss = max(500, min(10_000, int(deduct["new_balance"] * 0.05)))
                    await lb.server_leaderboard.modify_currency(uid, -chip_loss, allow_negative=True)
                    blackout = True
                state["chaos_effect"] = chaos_effect
                await self._save_sub_state(lb, uid, state)
                return web.json_response({
                    "success": True, "new_balance": deduct["new_balance"],
                    "item_id": item_id, "name": cat["name"],
                    "buzz": round(state["buzz"], 3),
                    "od_triggered": blackout, "od_chip_loss": chip_loss if blackout else 0,
                    "chaos_effect": chaos_effect,
                })

            # ── Named substance ────────────────────────────────────────────
            # Build intox load contribution (reduced by tolerance)
            od_load = cat.get("od_load", 0.2) * tol_factor
            state["intox_load"] = min(1.5, state.get("intox_load", 0.0) + od_load)

            # Heat
            state["heat"] = min(1.0, state.get("heat", 0.0) + cat.get("heat", 0.0))

            # Addiction climb
            addic_cur = state.setdefault("addiction", {}).get(item_id, 0.0)
            state["addiction"][item_id] = min(100.0, addic_cur + cat.get("addiction_rate", 10))

            # Tolerance increase per dose
            state.setdefault("tolerance", {})[item_id] = min(100.0, tol + cat.get("tolerance_gain", 0) * 100)

            # OD check
            od_triggered = False
            od_chip_loss = 0
            if state["intox_load"] >= self._SUBSTANCE_OD_CAP:
                antidote = state.get("antidote_charges", 0)
                if antidote > 0:
                    # Antidote absorbs the OD
                    state["antidote_charges"] = antidote - 1
                    state["intox_load"] = 0.5  # survived but load reset to half
                else:
                    # OD triggered — medbay
                    od_triggered = True
                    bal = deduct["new_balance"]
                    od_chip_loss = max(self._SUBSTANCE_OD_LOSS_MIN,
                                       min(self._SUBSTANCE_OD_LOSS_MAX, int(bal * self._SUBSTANCE_OD_LOSS_PCT)))
                    await lb.server_leaderboard.modify_currency(uid, -od_chip_loss, allow_negative=True)
                    await lb._record_audited_transaction(
                        user_id=uid, user_identity=identity, game_key="substance",
                        amount_delta=-od_chip_loss,
                        balance_before=deduct["new_balance"],
                        balance_after=deduct["new_balance"] - od_chip_loss,
                        outcome="overdose",
                    )
                    # Clear all active effects
                    state["active"] = {}
                    state["intox_load"] = 0.0
                    state["in_medbay_until"] = now + self._SUBSTANCE_MEDBAY_SECS
                    state["chaos_effect"] = None
                    await self._save_sub_state(lb, uid, state)
                    return web.json_response({
                        "success": True, "new_balance": deduct["new_balance"] - od_chip_loss,
                        "item_id": item_id, "name": cat["name"],
                        "od_triggered": True, "od_chip_loss": od_chip_loss,
                        "chaos_effect": None,
                    })

            # Register active substance
            prev = state.get("active", {}).get(item_id, {})
            prev_dose = prev.get("dose_count", 0) if prev.get("expires_at", 0) > now else 0
            state.setdefault("active", {})[item_id] = {
                "expires_at": now + cat["duration"],
                "comedown_until": now + cat["duration"] + cat.get("comedown", 0),
                "dose_count": prev_dose + 1,
            }

            # Update vice_luck_mult to include substance odds
            odds_mod, payout_mult = self._compute_substance_mults(state, now)
            cur_buffs = await lb.server_leaderboard.get_buffs(uid)
            base_vice = float(cur_buffs.get("vice_luck_mult", 1.0))
            # Blend: keep the existing base vice luck, layer substance mult on top
            new_vice = min(self._VICE_LUCK_CAP * 1.5, base_vice * (1.0 + max(0, odds_mod)))
            new_vice_exp = max(cur_buffs.get("vice_luck_expires_at", now), now) + cat["duration"]
            await lb.server_leaderboard.set_buff(uid, vice_luck_mult=new_vice, vice_luck_expires_at=new_vice_exp)

            state["chaos_effect"] = chaos_effect
            await self._save_sub_state(lb, uid, state)

        return web.json_response({
            "success": True, "new_balance": deduct["new_balance"],
            "item_id": item_id, "name": cat["name"],
            "intox_load": round(state["intox_load"], 3),
            "heat": round(state["heat"], 3),
            "odds_mod": round(odds_mod, 4),
            "payout_mult": round(payout_mult, 4),
            "addiction": round(state["addiction"].get(item_id, 0), 1),
            "tolerance": round(state["tolerance"].get(item_id, 0), 1),
            "od_triggered": od_triggered,
            "od_chip_loss": od_chip_loss,
            "chaos_effect": chaos_effect,
        })

    async def handle_substance_state(self, request: web.Request) -> web.Response:
        claimed_raw = request.rel_url.query.get("user_id")
        claimed = self._parse_user_id(claimed_raw) if claimed_raw else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()

        now = time.time()
        async with self._txn_lock:
            state = await self._get_sub_state(lb, uid)
            state = self._clean_sub_state(state, now)
            chaos = state.pop("chaos_effect", None)
            state["chaos_effect"] = None  # consume it
            await self._save_sub_state(lb, uid, state)

        state["chaos_effect"] = chaos
        return web.json_response({"success": True, **state})

    async def handle_substance_item(self, request: web.Request) -> web.Response:
        """Use a safety item: detox_pack, antidote, or diner_food."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()

        item_id = str(body.get("item", ""))
        cat = self._SUBSTANCE_CATALOG.get(item_id)
        if not cat or cat.get("kind") != "item":
            raise web.HTTPBadRequest(reason="unknown safety item")

        async with self._txn_lock:
            now = time.time()
            cost = cat["price"]
            deduct = await lb.server_leaderboard.modify_currency(uid, -cost, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)

            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="substance", amount_delta=-cost,
                balance_before=deduct["previous_balance"], balance_after=deduct["new_balance"],
                outcome=f"buy_{item_id}",
            )

            state = await self._get_sub_state(lb, uid)

            resp: dict = {"success": True, "new_balance": deduct["new_balance"], "item_id": item_id}
            if item_id == "detox_pack":
                state["active"] = {}
                state["intox_load"] = 0.0
                state["buzz"] = 0.0
                for sid in list(state.get("addiction", {})):
                    state["addiction"][sid] = max(0, state["addiction"][sid] - 10)
                resp["detox_cleared"] = True
                await lb.server_leaderboard.set_buff(uid, vice_luck_mult=1.0, vice_luck_expires_at=0.0)
            elif item_id == "antidote":
                state["antidote_charges"] = state.get("antidote_charges", 0) + 1
                resp["antidote_added"] = True
            elif item_id == "diner_food":
                state["buzz"] = max(0.0, state.get("buzz", 0) * 0.50)
                resp["buzz_cleared"] = round(state["buzz"], 3)

            await self._save_sub_state(lb, uid, state)

        return web.json_response(resp)

    # ── Trivia (single-player) ───────────────────────────────────────────
    async def handle_trivia_start(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        session = await self._client_session()
        try:
            async with session.get("https://opentdb.com/api.php?amount=1&type=multiple") as resp:
                data = await resp.json()
            q = data["results"][0]
        except Exception:
            return web.json_response({"success": False, "reason": "Could not fetch a question. Try again."}, status=502)

        question = html.unescape(q["question"])
        correct = html.unescape(q["correct_answer"])
        options = [correct] + [html.unescape(a) for a in q["incorrect_answers"]]
        random.shuffle(options)
        difficulty = q.get("difficulty", "easy")
        self.trivia_games[uid] = {"correct": correct, "difficulty": difficulty}
        return web.json_response({
            "success": True, "question": question, "options": options,
            "category": html.unescape(q.get("category", "")), "difficulty": difficulty,
            "reward": TRIVIA_REWARDS.get(difficulty, 50),
        })

    async def handle_trivia_answer(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        entry = self.trivia_games.pop(uid, None)
        if not entry:
            # JSON (not HTTPBadRequest) so the client's tolerant fetch gets a
            # parseable reason — a raw 400 used to render as answer "undefined".
            return web.json_response(
                {"success": False, "reason": "No active question — start a new one."},
                status=400,
            )
        choice = str(body.get("answer", ""))
        correct = entry["correct"]
        won = choice == correct
        reward = TRIVIA_REWARDS.get(entry["difficulty"], 50) if won else 0
        new_balance = None
        audit_id = None
        buff = None
        if won:
            # Same buff treatment as the command-trivia reward path.
            reward, buff = await self._apply_winnings_buffs(uid, reward)
            credit = await lb.server_leaderboard.modify_currency(uid, reward)
            new_balance = credit["new_balance"]
            audit = await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="trivia", amount_delta=reward,
                balance_before=credit["previous_balance"], balance_after=credit["new_balance"], outcome="win",
            )
            audit_id = audit.get("audit_id")
            try:
                await lb.server_leaderboard.award_rpg_xp(uid, 15)
            except Exception:
                pass
        else:
            stats = await lb.server_leaderboard.get_user_stats(uid)
            new_balance = stats.get("currency", 0)
        return web.json_response({"success": True, "correct": won, "correct_answer": correct, "reward": reward, "buff": buff, "new_balance": new_balance, "audit_id": audit_id})

    # ── Overwatch (read-only info proxies + Bucks-paying ability quiz) ────
    #
    # The read-only endpoints proxy the *shared* OverwatchAPI instance owned by
    # the Overwatch cog (cogs/overwatch.py: self.api), so the activity and the
    # Discord commands hit one TTLCache (24h static / 1h stats / 10m player) and
    # add no extra OverFast load. They need no auth — this is public game data
    # and moves no money (mirrors handle_health). Only the quiz resolves a user.
    def _ow_cog(self):
        cog = self.bot.get_cog("Overwatch")
        if cog is None:
            raise web.HTTPServiceUnavailable(reason="Overwatch features unavailable")
        return cog

    def _ow_api(self):
        return self._ow_cog().api

    @staticmethod
    async def _ow_guard(coro):
        """Await an OverwatchAPI call, mapping upstream failures to clean HTTP
        errors (404 for not-found, 502 for everything else)."""
        try:
            return await coro
        except PlayerNotFoundError:
            raise web.HTTPNotFound(reason="Not found")
        except OverwatchAPIError as exc:
            raise web.HTTPBadGateway(reason=str(exc))

    async def handle_ow_heroes(self, request: web.Request) -> web.Response:
        role = request.query.get("role") or None
        data = await self._ow_guard(self._ow_api().get_heroes(role=role))
        return web.json_response(data)

    async def handle_ow_hero(self, request: web.Request) -> web.Response:
        key = request.match_info["key"]
        cog = self._ow_cog()
        hero = await self._ow_guard(cog.api.get_hero(key))
        # Bundle counter intel + the current competitive stat row so the hero
        # detail view is a single round-trip.
        counters = cog._load_counters().get(key)
        stats_entry = None
        try:
            stats = await cog.api.get_hero_stats(DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION)
            stats_entry = next((s for s in (stats or []) if s.get("hero") == key), None)
        except OverwatchAPIError:
            stats_entry = None
        return web.json_response({"hero": hero, "counters": counters, "stats": stats_entry})

    async def handle_ow_stats(self, request: web.Request) -> web.Response:
        q = request.query
        platform = PLATFORM_ALIASES.get((q.get("platform") or "").lower(), DEFAULT_PLATFORM)
        gm_raw = (q.get("gamemode") or "").lower()
        gamemode = "quickplay" if gm_raw in ("qp", "quickplay") else DEFAULT_GAMEMODE
        region = REGION_ALIASES.get((q.get("region") or "").lower(), DEFAULT_REGION)
        role = q.get("role") or None
        division = DIVISION_ALIASES.get((q.get("division") or "").lower()) if q.get("division") else None
        # Divisions only exist for PC competitive; drop it otherwise so OverFast
        # doesn't 422.
        if gamemode != "competitive" or platform != "pc":
            division = None
        data = await self._ow_guard(self._ow_api().get_hero_stats(
            platform, gamemode, region, role=role, competitive_division=division))
        return web.json_response({
            "platform": platform, "gamemode": gamemode, "region": region,
            "role": role, "division": division, "stats": data,
        })

    async def handle_ow_roles(self, request: web.Request) -> web.Response:
        return web.json_response(await self._ow_guard(self._ow_api().get_roles()))

    async def handle_ow_gamemodes(self, request: web.Request) -> web.Response:
        return web.json_response(await self._ow_guard(self._ow_api().get_gamemodes()))

    async def handle_ow_maps(self, request: web.Request) -> web.Response:
        gamemode = request.query.get("gamemode") or None
        return web.json_response(await self._ow_guard(self._ow_api().get_maps(gamemode=gamemode)))

    async def handle_ow_counters(self, request: web.Request) -> web.Response:
        key = request.match_info["key"]
        cog = self._ow_cog()
        counters = cog._load_counters()
        entry = counters.get(key)
        if entry is None:
            raise web.HTTPNotFound(reason="No counter data for that hero")
        return web.json_response({"hero": key, "counters": entry, "meta": counters.get("_meta", {})})

    async def handle_ow_player_search(self, request: web.Request) -> web.Response:
        name = (request.query.get("name") or "").strip()
        if not name:
            raise web.HTTPBadRequest(reason="name query parameter is required")
        data = await self._ow_guard(self._ow_api().search_players(name, limit=10))
        return web.json_response(data)

    async def handle_ow_player_summary(self, request: web.Request) -> web.Response:
        pid = request.match_info["player_id"].replace("#", "-")
        return web.json_response(await self._ow_guard(self._ow_api().get_player_summary(pid)))

    async def handle_ow_player_stats(self, request: web.Request) -> web.Response:
        pid = request.match_info["player_id"].replace("#", "-")
        gamemode = request.query.get("gamemode") or None
        platform = request.query.get("platform") or None
        return web.json_response(await self._ow_guard(
            self._ow_api().get_player_stats_summary(pid, gamemode=gamemode, platform=platform)))

    async def handle_ow_player_career(self, request: web.Request) -> web.Response:
        pid = request.match_info["player_id"].replace("#", "-")
        gamemode = request.query.get("gamemode") or DEFAULT_GAMEMODE
        platform = request.query.get("platform") or None
        hero = request.query.get("hero") or None
        return web.json_response(await self._ow_guard(
            self._ow_api().get_player_career(pid, gamemode, platform=platform, hero=hero)))

    @staticmethod
    def _quiz_cooldown_remaining(cooldowns: dict, uid: int, window: float) -> int:
        """Whole seconds left on a per-user quiz payout cooldown (0 = ready)."""
        rem = window - (time.monotonic() - cooldowns.get(uid, 0.0))
        if rem <= 0:
            return 0
        return int(rem) + (1 if rem % 1 else 0)

    async def handle_ow_quiz_start(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        # Gate at start so players never face a question they can't be paid for —
        # the client shows a countdown instead of a confusing "too fast" miss.
        remaining = self._quiz_cooldown_remaining(self.ow_quiz_cooldowns, uid, OW_QUIZ_COOLDOWN_SECONDS)
        if remaining > 0:
            return web.json_response({
                "success": False, "on_cooldown": True, "remaining_seconds": remaining,
                "cooldown_seconds": OW_QUIZ_COOLDOWN_SECONDS,
                "reason": f"On cooldown — next quiz in {remaining}s.",
            }, status=429)
        api = self._ow_api()
        try:
            heroes = await api.get_heroes()
        except OverwatchAPIError as exc:
            return web.json_response({"success": False, "reason": str(exc)}, status=502)
        if not heroes or len(heroes) < 4:
            return web.json_response({"success": False, "reason": "Not enough hero data for a quiz."}, status=502)
        sample = random.sample(heroes, 4)
        correct = random.choice(sample)
        try:
            full = await api.get_hero(correct["key"])
        except OverwatchAPIError as exc:
            return web.json_response({"success": False, "reason": str(exc)}, status=502)
        abilities = (full or {}).get("abilities") or []
        if not abilities:
            return web.json_response({"success": False, "reason": "Could not load hero ability data."}, status=502)
        ability = random.choice(abilities)
        correct_name = full.get("name") or correct.get("name")
        options = [h["name"] for h in sample]
        random.shuffle(options)
        self.ow_quiz_games[uid] = {"correct_name": correct_name}
        return web.json_response({
            "success": True,
            "ability": {"name": ability.get("name"), "description": ability.get("description", "")},
            "hero_portrait": full.get("portrait"),
            "options": options,
            "reward_min": OW_QUIZ_REWARD_MIN,
            "reward_max": OW_QUIZ_REWARD_MAX,
        })

    async def handle_ow_quiz_answer(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        entry = self.ow_quiz_games.pop(uid, None)
        if not entry:
            return web.json_response(
                {"success": False, "reason": "No active quiz — start a new one."}, status=400)
        choice = str(body.get("answer", ""))
        correct_name = entry["correct_name"]
        won = choice == correct_name
        reward = 0
        buff = None
        new_balance = None
        audit_id = None
        on_cooldown = False
        # Stats parity with the Discord quiz: always record the win/loss.
        try:
            await lb.server_leaderboard.record_game_result(uid, OW_QUIZ_GAME_KEY, won)
        except Exception:
            pass
        cooldown_remaining = 0
        if won:
            now = time.monotonic()
            if now - self.ow_quiz_cooldowns.get(uid, 0.0) < OW_QUIZ_COOLDOWN_SECONDS:
                on_cooldown = True  # correct, but too soon since the last payout
                cooldown_remaining = self._quiz_cooldown_remaining(
                    self.ow_quiz_cooldowns, uid, OW_QUIZ_COOLDOWN_SECONDS)
            else:
                self.ow_quiz_cooldowns[uid] = now
                reward = random.randint(OW_QUIZ_REWARD_MIN, OW_QUIZ_REWARD_MAX)
                reward, buff = await self._apply_winnings_buffs(uid, reward)
                credit = await lb.server_leaderboard.modify_currency(uid, reward)
                new_balance = credit["new_balance"]
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity, game_key=OW_QUIZ_GAME_KEY,
                    amount_delta=reward, balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"], outcome="win",
                )
                audit_id = audit.get("audit_id")
                try:
                    await lb.server_leaderboard.award_rpg_xp(uid, 10)
                except Exception:
                    pass
        if new_balance is None:
            stats = await lb.server_leaderboard.get_user_stats(uid)
            new_balance = stats.get("currency", 0)
        return web.json_response({
            "success": True, "correct": won, "correct_answer": correct_name,
            "reward": reward, "buff": buff, "new_balance": new_balance,
            "audit_id": audit_id, "on_cooldown": on_cooldown,
            "remaining_seconds": cooldown_remaining,
        })

    # ── Fortnite (read-only info proxies + cosmetics quiz) ────────────────
    #
    # No Discord cog backs this, so the Activity API owns the FortniteAPI client
    # (self.fortnite) and its TTL cache. Read-only endpoints need no auth (public
    # game data, no money); only the quiz resolves a user and moves Bucks.
    @staticmethod
    async def _fn_guard(coro):
        """Await a FortniteAPI call, mapping upstream failures to a 502."""
        try:
            return await coro
        except FortniteAPIError as exc:
            raise web.HTTPBadGateway(reason=str(exc))

    async def handle_fn_shop(self, request: web.Request) -> web.Response:
        return web.json_response(await self._fn_guard(self.fortnite.get_shop()))

    async def handle_fn_news(self, request: web.Request) -> web.Response:
        return web.json_response(await self._fn_guard(self.fortnite.get_news()))

    async def handle_fn_map(self, request: web.Request) -> web.Response:
        return web.json_response(await self._fn_guard(self.fortnite.get_map()))

    async def handle_fn_quiz_start(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        remaining = self._quiz_cooldown_remaining(self.fn_quiz_cooldowns, uid, FN_QUIZ_COOLDOWN_SECONDS)
        if remaining > 0:
            return web.json_response({
                "success": False, "on_cooldown": True, "remaining_seconds": remaining,
                "cooldown_seconds": FN_QUIZ_COOLDOWN_SECONDS,
                "reason": f"On cooldown — next quiz in {remaining}s.",
            }, status=429)
        try:
            outfits = await self.fortnite.get_quiz_outfits()
        except FortniteAPIError as exc:
            return web.json_response({"success": False, "reason": str(exc)}, status=502)
        if not outfits or len(outfits) < 4:
            return web.json_response({"success": False, "reason": "Not enough cosmetic data for a quiz."}, status=502)
        sample = random.sample(outfits, 4)
        correct = random.choice(sample)
        options = [o["name"] for o in sample]
        random.shuffle(options)
        self.fn_quiz_games[uid] = {"correct_name": correct["name"]}
        return web.json_response({
            "success": True,
            "image": correct.get("icon"),
            "options": options,
            "reward_min": FN_QUIZ_REWARD_MIN,
            "reward_max": FN_QUIZ_REWARD_MAX,
        })

    async def handle_fn_quiz_answer(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        entry = self.fn_quiz_games.pop(uid, None)
        if not entry:
            return web.json_response(
                {"success": False, "reason": "No active quiz — start a new one."}, status=400)
        choice = str(body.get("answer", ""))
        correct_name = entry["correct_name"]
        won = choice == correct_name
        reward = 0
        buff = None
        new_balance = None
        audit_id = None
        on_cooldown = False
        try:
            await lb.server_leaderboard.record_game_result(uid, FN_QUIZ_GAME_KEY, won)
        except Exception:
            pass
        cooldown_remaining = 0
        if won:
            now = time.monotonic()
            if now - self.fn_quiz_cooldowns.get(uid, 0.0) < FN_QUIZ_COOLDOWN_SECONDS:
                on_cooldown = True
                cooldown_remaining = self._quiz_cooldown_remaining(
                    self.fn_quiz_cooldowns, uid, FN_QUIZ_COOLDOWN_SECONDS)
            else:
                self.fn_quiz_cooldowns[uid] = now
                reward = random.randint(FN_QUIZ_REWARD_MIN, FN_QUIZ_REWARD_MAX)
                reward, buff = await self._apply_winnings_buffs(uid, reward)
                credit = await lb.server_leaderboard.modify_currency(uid, reward)
                new_balance = credit["new_balance"]
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity, game_key=FN_QUIZ_GAME_KEY,
                    amount_delta=reward, balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"], outcome="win",
                )
                audit_id = audit.get("audit_id")
                try:
                    await lb.server_leaderboard.award_rpg_xp(uid, 10)
                except Exception:
                    pass
        if new_balance is None:
            stats = await lb.server_leaderboard.get_user_stats(uid)
            new_balance = stats.get("currency", 0)
        return web.json_response({
            "success": True, "correct": won, "correct_answer": correct_name,
            "reward": reward, "buff": buff, "new_balance": new_balance,
            "audit_id": audit_id, "on_cooldown": on_cooldown,
            "remaining_seconds": cooldown_remaining,
        })

    # ── Wordle (daily — same puzzle, rewards and once-per-day as !wordle) ─
    def _wordle_results_store(self) -> dict:
        """Per-user finished-day results, shared with the Casino cog's command
        version when it's loaded (same process) so a day played on either
        surface counts on both."""
        casino = self.bot.get_cog("Casino")
        if casino is not None and hasattr(casino, "_wordle_played_today"):
            return casino._wordle_played_today
        return self._wordle_results_fallback

    @staticmethod
    def _wordle_states(emojis) -> list[str]:
        return [{"🟩": "correct", "🟨": "present"}.get(e, "absent") for e in emojis]

    @classmethod
    def _wordle_row(cls, word: str, emojis: list[str]) -> dict:
        return {"word": word, "states": cls._wordle_states(emojis)}

    async def handle_wordle_leaderboard(self, request: web.Request) -> web.Response:
        """Today's tile grids for everyone who finished — the colored squares
        only (no words/answer), so it spoils nothing and reads like sharing your
        Wordle result. Winners first (fewest guesses), then the rest."""
        from datetime import date
        await self._resolve_user(request, None, require_user=False)
        today = date.today().isoformat()
        store = self._wordle_results_store()
        entries = []
        for uid, rec in list(store.items()):
            if not isinstance(rec, dict) or rec.get("date") != today:
                continue
            guesses = rec.get("guesses") or []
            entries.append({
                "uid": uid,
                "name": await self._resolve_display_name(uid, fallback="Player"),
                "won": bool(rec.get("won")),
                "guesses": len(guesses),
                "grid": [self._wordle_states(em) for (_w, em) in guesses],
            })
        entries.sort(key=lambda e: (not e["won"], e["guesses"] if e["won"] else 99))
        avatars = self._avatars_for(e["uid"] for e in entries)
        return web.json_response({"success": True, "date": today, "entries": entries, "avatars": avatars})

    def _wordle_payload(self, *, rows: list[dict], done: bool, won: bool,
                        answer: str | None = None, **extra) -> dict:
        from cogs.casino_views.wordle_view import WORDLE_MAX_GUESSES
        return {
            "success": True,
            "rows": rows,
            "max_guesses": WORDLE_MAX_GUESSES,
            "guesses_left": WORDLE_MAX_GUESSES - len(rows),
            "done": done,
            "won": won,
            "answer": answer if done else None,
            **extra,
        }

    async def handle_wordle_state(self, request: web.Request) -> web.Response:
        """Today's board for this user: finished recap, in-progress board, or fresh."""
        from datetime import date
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        today = date.today().isoformat()

        played = self._wordle_results_store().get(uid)
        if played and played.get("date") == today:
            rows = [self._wordle_row(w, e) for w, e in played.get("guesses", [])]
            return web.json_response(self._wordle_payload(
                rows=rows, done=True, won=bool(played.get("won")), answer=played.get("answer"),
            ))
        game = self.wordle_games.get(uid)
        if game and game.get("date") == today:
            rows = [self._wordle_row(w, e) for w, e in game["guesses"]]
            return web.json_response(self._wordle_payload(rows=rows, done=False, won=False))
        self.wordle_games.pop(uid, None)  # stale board from a previous day
        return web.json_response(self._wordle_payload(rows=[], done=False, won=False))

    async def handle_wordle_guess(self, request: web.Request) -> web.Response:
        from datetime import date
        from cogs.casino_views.wordle_view import (
            get_daily_word, score_guess, WORDLE_MAX_GUESSES,
            WORDLE_REWARD_BASE, WORDLE_GUESS_BONUS,
        )
        from utils.wordle_words import is_valid_guess
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        guess = str(body.get("guess", "")).strip().upper()
        if len(guess) != 5 or not guess.isalpha():
            return web.json_response({"success": False, "reason": "Guess must be exactly 5 letters."}, status=400)
        if not is_valid_guess(guess):
            return web.json_response({"success": False, "reason": f"{guess} isn't in the word list."}, status=400)

        async with self._txn_lock:
            today = date.today().isoformat()
            store = self._wordle_results_store()
            played = store.get(uid)
            if played and played.get("date") == today:
                return web.json_response(
                    {"success": False, "reason": "You already played today's Wordle — come back tomorrow!"},
                    status=409,
                )
            game = self.wordle_games.get(uid)
            if not game or game.get("date") != today:
                game = {"date": today, "guesses": [], "identity": identity}
                self.wordle_games[uid] = game

            answer = get_daily_word()
            emojis = score_guess(guess, answer)
            game["guesses"].append((guess, emojis))
            rows = [self._wordle_row(w, e) for w, e in game["guesses"]]
            won = guess == answer
            done = won or len(game["guesses"]) >= WORDLE_MAX_GUESSES
            if not done:
                return web.json_response(self._wordle_payload(rows=rows, done=False, won=False))

            # Terminal — settle exactly like the command (no buff multiplier;
            # "wordle" is a non-gambling key) and share the daily result.
            guess_num = len(game["guesses"])
            reward = WORDLE_REWARD_BASE + WORDLE_GUESS_BONUS[guess_num - 1] if won else 0
            new_balance = None
            if won:
                credit = await lb.server_leaderboard.modify_currency(uid, reward)
                new_balance = credit["new_balance"]
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity, game_key="wordle",
                    amount_delta=reward, balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"], outcome=f"win_guess_{guess_num}",
                )
            else:
                stats = await lb.server_leaderboard.get_user_stats(uid)
                new_balance = stats.get("currency", 0)
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity, game_key="wordle",
                    amount_delta=0, balance_before=new_balance,
                    balance_after=new_balance, outcome="loss",
                )
            await lb.server_leaderboard.record_game_result(uid, "wordle", won)
            store[uid] = {"date": today, "guesses": list(game["guesses"]),
                          "answer": answer, "won": won}
            self.wordle_games.pop(uid, None)
            return web.json_response(self._wordle_payload(
                rows=rows, done=True, won=won, answer=answer,
                reward=reward, new_balance=new_balance, audit_id=audit.get("audit_id"),
            ))

    # ── The Tower (solo crash climb — mines-style stateful) ─────────────
    async def handle_tower_deal(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        async with self._txn_lock:
            if uid in self.tower_games:
                raise web.HTTPConflict(reason="Finish your current climb first")
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            game = TowerGame(bet)
            self.tower_games[uid] = {"game": game, "identity": identity}
            return web.json_response({"success": True, **game.state()})

    async def _tower_action(self, request: web.Request, fn) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        async with self._txn_lock:
            entry = self.tower_games.get(uid)
            if not entry:
                raise web.HTTPBadRequest(reason="No active climb")
            game = entry["game"]
            res = fn(game)
            if not res.get("ok"):
                raise web.HTTPBadRequest(reason=res.get("error", "invalid"))
            if game.resolved:
                nb, aid, buff = await self._settle_simple(
                    uid, entry["identity"], "tower", game.result["net"], game.bet,
                    result=game.result,
                )
                self.tower_games.pop(uid, None)
                return web.json_response({"success": True, "new_balance": nb,
                                          "audit_id": aid, "buff": buff, **game.state()})
            return web.json_response({"success": True, **game.state()})

    async def handle_tower_climb(self, request: web.Request) -> web.Response:
        return await self._tower_action(request, lambda g: g.climb())

    async def handle_tower_cashout(self, request: web.Request) -> web.Response:
        return await self._tower_action(request, lambda g: g.cash_out())

    # ── Daily 2048 (milestone ladder, non-gambling like wordle) ─────────
    def _p2048_today(self, uid: int) -> dict:
        from datetime import date
        today = date.today().isoformat()
        entry = self.p2048_games.get(uid)
        if not entry or entry["date"] != today:
            entry = {"date": today, "game": Game2048(f"{today}:{uid}"), "claimed": set()}
            self.p2048_games[uid] = entry
        return entry

    async def _p2048_payload(self, uid, identity, entry, lb) -> dict:
        """Board state + pay any newly reached milestones (once per day each)."""
        game = entry["game"]
        st = game.state()
        payouts = []
        for tile, amount in sorted(P2048_MILESTONES.items()):
            if st["highest"] >= tile and tile not in entry["claimed"]:
                entry["claimed"].add(tile)
                credit = await lb.server_leaderboard.modify_currency(uid, amount)
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity, game_key="puzzle2048",
                    amount_delta=amount, balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"], outcome=f"milestone_{tile}",
                )
                payouts.append({"tile": tile, "reward": amount, "audit_id": audit.get("audit_id"),
                                "new_balance": credit["new_balance"]})
        if st["game_over"]:
            await lb.server_leaderboard.record_game_result(uid, "puzzle2048", st["highest"] >= 512)
        return {"success": True, **st, "milestones": P2048_MILESTONES,
                "claimed": sorted(entry["claimed"]), "payouts": payouts}

    async def handle_2048_state(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        async with self._txn_lock:
            entry = self._p2048_today(uid)
            return web.json_response(await self._p2048_payload(uid, identity, entry, lb))

    async def handle_2048_move(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        direction = str(body.get("direction", ""))
        async with self._txn_lock:
            entry = self._p2048_today(uid)
            res = entry["game"].move(direction)
            if not res.get("ok"):
                return web.json_response({"success": False, "reason": res.get("error", "Invalid move")}, status=400)
            return web.json_response(await self._p2048_payload(uid, identity, entry, lb))

    # ── Daily Solitaire (seeded Klondike, win bonus + move leaderboard) ──
    SOLITAIRE_BASE_REWARD = 750

    def _sol_today(self, uid: int, identity) -> dict:
        from datetime import date
        today = date.today().isoformat()
        entry = self.sol_games.get(uid)
        if not entry or entry["date"] != today:
            entry = {"date": today, "game": SolitaireGame(solitaire_daily_seed(uid)),
                     "identity": identity, "rewarded": False}
            self.sol_games[uid] = entry
        return entry

    async def _sol_payload(self, uid, entry, lb) -> dict:
        game = entry["game"]
        st = game.state()
        extra: dict = {"success": True, "stuck": game.is_stuck()}
        if st["won"] and not entry["rewarded"]:
            entry["rewarded"] = True
            # Fewer moves -> bigger bonus (750 base, up to ~1500).
            reward = self.SOLITAIRE_BASE_REWARD + max(0, 750 - 5 * st["move_count"])
            credit = await lb.server_leaderboard.modify_currency(uid, reward)
            audit = await lb._record_audited_transaction(
                user_id=uid, user_identity=entry["identity"], game_key="solitaire",
                amount_delta=reward, balance_before=credit["previous_balance"],
                balance_after=credit["new_balance"], outcome=f"win_{st['move_count']}_moves",
            )
            await lb.server_leaderboard.record_game_result(uid, "solitaire", True)
            name = (entry["identity"] or {}).get("username") or f"user{uid}"
            try:
                await self.scores.submit_score(uid, name, f"solitaire-{entry['date']}",
                                               st["move_count"], direction="lower")
            except Exception:
                logger.exception("Solitaire leaderboard submit failed")
            extra["reward"] = reward
            extra["new_balance"] = credit["new_balance"]
            extra["audit_id"] = audit.get("audit_id")
        return {**extra, **st}

    async def handle_sol_state(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        async with self._txn_lock:
            entry = self._sol_today(uid, identity)
            return web.json_response(await self._sol_payload(uid, entry, lb))

    async def handle_sol_move(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        spec = body.get("spec")
        if not isinstance(spec, dict):
            raise web.HTTPBadRequest(reason="spec must be an object")
        async with self._txn_lock:
            entry = self._sol_today(uid, identity)
            res = entry["game"].move(spec)
            if not res.get("ok"):
                return web.json_response({"success": False, "reason": res.get("error", "Invalid move")}, status=400)
            return web.json_response(await self._sol_payload(uid, entry, lb))

    async def handle_sol_leaderboard(self, request: web.Request) -> web.Response:
        """Today's fewest-moves completions."""
        from datetime import date
        await self._resolve_user(request, None, require_user=False)
        track = f"solitaire-{date.today().isoformat()}"
        return web.json_response({"track": track,
                                  "leaderboard": await self._clean_leaderboard_names(
                                      self.scores.get_score_leaderboard(track, 10, direction="lower"))})

    # ── Crossy Bucks (arcade: Bucks drip with distance + leaderboard) ───
    CROSSY_MAX_RUN = 2000        # sanity cap on a single run's distance
    CROSSY_BUCKS_PER_ROW = 0.2   # 1 Buck per 5 rows
    CROSSY_DAILY_CAP = 2000      # max Bucks earned from crossy per day

    async def handle_crossy_score(self, request: web.Request) -> web.Response:
        """Submit a finished run: pays a capped Bucks drip for distance and
        keeps the all-time best-distance leaderboard."""
        from datetime import date
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            distance = int(body.get("distance"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="distance must be an integer")
        if not 1 <= distance <= self.CROSSY_MAX_RUN:
            raise web.HTTPBadRequest(reason="distance out of range")

        async with self._txn_lock:
            today = date.today().isoformat()
            earned = getattr(self, "_crossy_earned", None)
            if earned is None or earned.get("date") != today:
                earned = {"date": today, "by_uid": {}}
                self._crossy_earned = earned
            already = earned["by_uid"].get(uid, 0)
            reward = min(int(distance * self.CROSSY_BUCKS_PER_ROW),
                         max(0, self.CROSSY_DAILY_CAP - already))
            audit_id = None
            new_balance = None
            if reward > 0:
                earned["by_uid"][uid] = already + reward
                credit = await lb.server_leaderboard.modify_currency(uid, reward)
                new_balance = credit["new_balance"]
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity, game_key="crossy",
                    amount_delta=reward, balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"], outcome=f"run_{distance}",
                )
                audit_id = audit.get("audit_id")
            await lb.server_leaderboard.record_game_result(uid, "crossy", distance >= 50)
            name = (identity or {}).get("username") or f"user{uid}"
            sub = await self.scores.submit_score(uid, name, "crossy", distance, direction="higher")
            return web.json_response({
                "success": True, "distance": distance, "reward": reward,
                "daily_earned": earned["by_uid"].get(uid, already),
                "daily_cap": self.CROSSY_DAILY_CAP,
                "best": sub.get("best", distance), "improved": sub.get("improved", False),
                "new_balance": new_balance, "audit_id": audit_id,
            })

    async def handle_crossy_leaderboard(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        return web.json_response({
            "track": "crossy",
            "leaderboard": await self._clean_leaderboard_names(
                self.scores.get_score_leaderboard("crossy", 10, direction="higher")),
        })

    # ── Aim Trainer (arcade: client-side aim, server keeps board + payout) ──
    # The competitive run (3 timed rounds) is scored entirely on the client; the
    # server treats the submitted total as opaque and only sanity-bounds it, pays
    # a daily-capped Bucks drip, and keeps the all-time best-score leaderboard.
    # Open practice mode never submits. Higher score is better.
    AIM_MAX_SCORE = 100_000        # sanity cap on a single competitive run
    AIM_BUCKS_PER_POINT = 0.05     # 1 Buck per 20 points
    AIM_DAILY_CAP = 1500           # max Bucks earned from the aim trainer per day

    async def handle_aimtrainer_score(self, request: web.Request) -> web.Response:
        """Submit a finished competitive run (3 rounds): pays a capped Bucks drip
        for the total score and keeps the all-time best-score leaderboard."""
        from datetime import date
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            score = int(body.get("score"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="score must be an integer")
        if not 0 <= score <= self.AIM_MAX_SCORE:
            raise web.HTTPBadRequest(reason="score out of range")

        async with self._txn_lock:
            today = date.today().isoformat()
            earned = getattr(self, "_aim_earned", None)
            if earned is None or earned.get("date") != today:
                earned = {"date": today, "by_uid": {}}
                self._aim_earned = earned
            already = earned["by_uid"].get(uid, 0)
            reward = min(int(score * self.AIM_BUCKS_PER_POINT),
                         max(0, self.AIM_DAILY_CAP - already))
            audit_id = None
            new_balance = None
            if reward > 0:
                earned["by_uid"][uid] = already + reward
                credit = await lb.server_leaderboard.modify_currency(uid, reward)
                new_balance = credit["new_balance"]
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity=identity, game_key="aimtrainer",
                    amount_delta=reward, balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"], outcome=f"run_{score}",
                )
                audit_id = audit.get("audit_id")
            # "Win" = a respectable run (cleared the warmup bar), for the W/L tally.
            await lb.server_leaderboard.record_game_result(uid, "aimtrainer", score >= 1000)
            name = (identity or {}).get("username") or f"user{uid}"
            sub = await self.scores.submit_score(uid, name, "aimtrainer", score, direction="higher")
            return web.json_response({
                "success": True, "score": score, "reward": reward,
                "daily_earned": earned["by_uid"].get(uid, already),
                "daily_cap": self.AIM_DAILY_CAP,
                "best": sub.get("best", score), "improved": sub.get("improved", False),
                "new_balance": new_balance, "audit_id": audit_id,
            })

    async def handle_aimtrainer_leaderboard(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        return web.json_response({
            "track": "aimtrainer",
            "leaderboard": await self._clean_leaderboard_names(
                self.scores.get_score_leaderboard("aimtrainer", 10, direction="higher")),
        })

    # ── AI Assistant (Professor Spanks via Activity) ───────────────────────
    async def handle_assistant_chat(self, request: web.Request) -> web.Response:
        """Chat with the AI assistant from the Activity.

        Delegates to the Assistant cog's ``_build_reply`` so the Activity
        shares the same LLM, persona, and per-user Mem0 memory as the bot's
        ``!ai`` / ``!ask`` commands.  The caller supplies ``mode`` ("roast" or
        "ask") to switch between the two system-prompt personas.
        """
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)

        message = str(body.get("message", "")).strip()
        if not message:
            raise web.HTTPBadRequest(reason="message required")

        mode = str(body.get("mode", "roast")).strip()
        if mode not in ("roast", "ask"):
            mode = "roast"

        display_name = None
        if identity:
            display_name = (
                identity.get("global_name")
                or identity.get("display_name")
                or identity.get("username")
            )
        if not display_name:
            display_name = self._known_name(uid) or f"User{uid}"

        assistant = self.bot.get_cog("Assistant")
        if assistant is None:
            return web.json_response({
                "success": True,
                "reply": "Professor Spanks is unavailable right now. Check back later.",
                "bot_name": "Professor Spanks",
            })

        from cogs.assistant import _SYSTEM_PROMPT, _ASK_SYSTEM_PROMPT
        system_prompt = _ASK_SYSTEM_PROMPT if mode == "ask" else _SYSTEM_PROMPT

        # Build a minimal duck-typed target — _build_reply only reads .id and
        # .display_name; no Discord API calls are made.
        target = SimpleNamespace(id=uid, display_name=display_name)

        try:
            reply = await assistant._build_reply(target, message, system_prompt=system_prompt)
        except Exception as exc:
            logger.warning("assistant chat error uid=%s: %s", uid, exc)
            reply = "Professor Spanks is temporarily unavailable. Check the logs."

        if reply:
            assistant._memory.append_turn(uid, message, reply)
            self.bot.loop.create_task(
                assistant._memory.store(uid, [{"role": "user", "content": message}])
            )

        return web.json_response({
            "success": True,
            "reply": reply or "...",
            "bot_name": "Professor Spanks",
        })

    async def handle_assistant_forget(self, request: web.Request) -> web.Response:
        """Wipe all assistant memory for the authenticated user."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)

        assistant = self.bot.get_cog("Assistant")
        if assistant is None:
            return web.json_response({"success": False, "reason": "Assistant cog not loaded"})

        await assistant._memory.delete_all(uid)
        return web.json_response({"success": True})

    # ── Music (view queue/now-playing + controls; playback is host-side) ─
    def _voice_client(self):
        vcs = getattr(self.bot, "voice_clients", None) or []
        return vcs[0] if vcs else None

    def _music_state(self, mc, vc) -> dict:
        guild_id = vc.guild.id if (vc and vc.guild) else None

        # Elapsed seconds for the current track, mirroring the nowplaying math.
        position = None
        if guild_id is not None:
            stored_start = getattr(mc, "_now_playing_start_monotonic", {}).get(guild_id)
            if isinstance(stored_start, (int, float)):
                position = max(0.0, time.monotonic() - stored_start)

        def song(s):
            if not s:
                return None
            return {"title": s.get("title", "?"), "requested_by": s.get("requested_by"),
                    "duration": s.get("duration"), "thumbnail": s.get("thumbnail"), "url": s.get("webpage_url"),
                    "position": position}
        def queue_item(q):
            return {
                "title": q.get("title", "?"),
                "requested_by": q.get("requested_by"),
                "thumbnail": q.get("thumbnail") or q.get("thumbnail_url"),
                "duration": q.get("duration"),
                "uploader": q.get("uploader") or q.get("channel"),
            }
        connected = bool(vc and vc.is_connected())
        # Wall-clock epoch when the current track started — lets the client
        # interpolate elapsed time without a separate endpoint.
        play_started_at = (time.time() - position) if position is not None else None
        return {
            "connected": connected,
            "playing": bool(vc and vc.is_playing()),
            "paused": bool(vc and vc.is_paused()),
            "current": song(getattr(mc, "current_song", None)),
            "queue": [queue_item(q) for q in getattr(mc, "queue", [])[:50]],
            "queue_len": len(getattr(mc, "queue", [])),
            "play_started_at": play_started_at,
            # The radio shares this voice client and bypasses the queue, so
            # without this the Music screen reads "nothing playing" mid-broadcast.
            "radio": self._radio_state(vc),
        }

    def _radio_state(self, vc) -> dict:
        """On-air payload from the Radio cog for the voice client's guild."""
        radio = self.bot.get_cog("Radio")
        guild = vc.guild if vc else None
        if radio is None or guild is None:
            return {"on_air": False}
        try:
            return radio.state_for(guild)
        except Exception:
            logger.warning("Could not read radio state", exc_info=True)
            return {"on_air": False}

    async def handle_music_state(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        mc = self.bot.get_cog("Music")
        if mc is None:
            return web.json_response({"connected": False, "playing": False, "paused": False, "current": None, "queue": [], "queue_len": 0})
        return web.json_response(self._music_state(mc, self._voice_client()))

    async def handle_music_control(self, request: web.Request) -> web.Response:
        await self._resolve_user(request, None, require_user=False)
        body = await self._read_json(request)
        action = str(body.get("action", ""))
        mc = self.bot.get_cog("Music")
        if mc is None:
            raise web.HTTPServiceUnavailable(reason="Music cog not loaded")
        vc = self._voice_client()
        if vc is None or not vc.is_connected():
            return web.json_response({"success": False, "reason": "Not playing in a voice channel."}, status=400)
        radio = self.bot.get_cog("Radio")
        on_air = bool(radio and vc.guild and radio.is_broadcasting(vc.guild.id))
        if action == "pause":
            vc.pause()
        elif action == "resume":
            vc.resume()
        elif action == "skip":
            # Radio: stopping trips its after-callback, which rolls the station
            # onto its next track (a fresh random offset for mix stations).
            vc.stop()  # the Music cog's after-callback advances the queue
        elif action == "stop":
            if on_air:
                # A bare vc.stop() would just make the radio re-tune itself.
                await radio.off_external(vc.guild)
            else:
                try:
                    mc.queue.clear()
                except Exception:
                    pass
                vc.stop()
        else:
            raise web.HTTPBadRequest(reason="action must be pause/resume/skip/stop")
        return web.json_response({"success": True, **self._music_state(mc, vc)})

    # ── Radio (GTA-style stations sharing the Music cog's voice client) ──
    def _require_radio(self):
        radio = self.bot.get_cog("Radio")
        if radio is None:
            raise web.HTTPServiceUnavailable(reason="Radio cog not loaded")
        return radio

    async def handle_radio_stations(self, request: web.Request) -> web.Response:
        """The full station lineup (seed games + custom imports) for the picker."""
        await self._resolve_user(request, None, require_user=False)
        radio = self.bot.get_cog("Radio")
        if radio is None:
            return web.json_response({"stations": [], "games": []})
        stations = radio.stations_payload()
        # Already sorted by the cog's GAME_ORDER, so first-seen order is right.
        games = list(dict.fromkeys(s["game"] for s in stations))
        return web.json_response({"stations": stations, "games": games})

    async def handle_radio_tune(self, request: web.Request) -> web.Response:
        """Tune a station, joining the requester's voice channel — mirrors !radio."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _identity, _trusted = await self._resolve_user(request, claimed)
        radio = self._require_radio()
        station = str(body.get("station", "")).strip()
        if not station:
            raise web.HTTPBadRequest(reason="station required")
        member = self._find_voice_member(uid)
        if member is None:
            return web.json_response(
                {"success": False, "reason": "Couldn't find you in the server — join a voice channel first."},
                status=400,
            )
        result = await radio.tune_external(member, station)
        mc = self.bot.get_cog("Music")
        state = self._music_state(mc, self._voice_client()) if mc else {}
        if not result.get("success"):
            return web.json_response({**result, **state}, status=400)
        return web.json_response({**result, **state})

    async def handle_radio_off(self, request: web.Request) -> web.Response:
        """Switch the radio off; the bot idles out like it does after music."""
        await self._resolve_user(request, None, require_user=False)
        radio = self._require_radio()
        vc = self._voice_client()
        if vc is None or vc.guild is None:
            return web.json_response({"success": False, "reason": "The radio isn't on."}, status=400)
        result = await radio.off_external(vc.guild)
        mc = self.bot.get_cog("Music")
        state = self._music_state(mc, self._voice_client()) if mc else {}
        status = 200 if result.get("success") else 400
        return web.json_response({**result, **state}, status=status)

    async def handle_music_seek(self, request: web.Request) -> web.Response:
        """Seek the current track to a position (seconds) from the DJ booth."""
        await self._resolve_user(request, None, require_user=False)
        body = await self._read_json(request)
        mc = self.bot.get_cog("Music")
        if mc is None:
            raise web.HTTPServiceUnavailable(reason="Music cog not loaded")
        vc = self._voice_client()
        if vc is None or not vc.is_connected():
            return web.json_response({"success": False, "reason": "Not playing in a voice channel."}, status=400)
        try:
            position = int(float(body.get("position")))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="position must be a number of seconds")
        result = await mc.seek_to(vc.guild, position)
        success = bool(result.get("success"))
        return web.json_response({
            "success": success,
            "reason": result.get("error"),
            **self._music_state(mc, self._voice_client()),
        })

    def _find_voice_member(self, uid: int):
        """Find the Discord Member for *uid* across the bot's guilds, preferring
        one currently in a voice channel (so the activity can join them)."""
        fallback = None
        for guild in self.bot.guilds:
            member = guild.get_member(uid)
            if member is None:
                continue
            if member.voice is not None and member.voice.channel is not None:
                return member
            fallback = fallback or member
        return fallback

    async def handle_music_search(self, request: web.Request) -> web.Response:
        """Search YouTube / SoundCloud for the DJ console (free yt-dlp search).

        Read-only: returns normalized result rows the client can queue via the
        existing /api/music/queue endpoint. Requires a valid session but moves
        no money and touches no voice state."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        await self._resolve_user(request, claimed, require_user=False)
        mc = self.bot.get_cog("Music")
        if mc is None:
            raise web.HTTPServiceUnavailable(reason="Music cog not loaded")
        query = str(body.get("query", "")).strip()
        if not query:
            raise web.HTTPBadRequest(reason="query required")
        source = str(body.get("source", "both"))
        if source not in ("youtube", "soundcloud", "both"):
            source = "both"
        limit = self._coerce_int(body.get("limit", 8), field="limit")
        results = await mc.search_external(query, source=source, limit=limit)
        return web.json_response({"results": results, "query": query, "source": source})

    async def handle_music_queue(self, request: web.Request) -> web.Response:
        """Resolve a track and queue it (next or end), joining the requester's
        voice channel if the bot isn't connected — mirroring !play / !playnext.

        Routes through ``Music.enqueue_external`` so the activity uses the exact
        same queue/playback path as the text commands."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _identity, _trusted = await self._resolve_user(request, claimed)
        mc = self.bot.get_cog("Music")
        if mc is None:
            raise web.HTTPServiceUnavailable(reason="Music cog not loaded")
        query = str(body.get("query", "")).strip()
        if not query:
            raise web.HTTPBadRequest(reason="query required")
        front = str(body.get("position", "end")) == "next"
        member = self._find_voice_member(uid)
        if member is None:
            return web.json_response(
                {"success": False, "reason": "Couldn't find you in the server — join a voice channel first."},
                status=400,
            )
        result = await mc.enqueue_external(member, query, front=front)
        if not result.get("success"):
            return web.json_response(result, status=400)
        return web.json_response({
            "success": True,
            "queued": result.get("title", "?"),
            "position": result.get("position", "end"),
            "started": result.get("started", False),
            **self._music_state(mc, self._voice_client()),
        })

    @staticmethod
    def _coerce_int(value, *, field: str) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason=f"{field} must be an integer")

    async def _mutate_queue(self, mc, mutate):
        """Run *mutate* against ``mc.queue`` under the cog's queue lock if present.

        ``mutate`` is a zero-arg callable performing the list mutation; mirrors
        the synchronous list edits the !remove / queue commands do under
        ``_queue_lock``.
        """
        lock = getattr(mc, "_queue_lock", None)
        if lock is not None:
            async with lock:
                return mutate()
        return mutate()

    async def handle_music_queue_remove(self, request: web.Request) -> web.Response:
        """Remove the queue item at *index* (0-based, matching the read endpoint's
        ``queue`` array). Mirrors the !remove command's bounds-checked pop."""
        await self._resolve_user(request, None, require_user=False)
        body = await self._read_json(request)
        index = self._coerce_int(body.get("index"), field="index")
        mc = self.bot.get_cog("Music")
        if mc is None:
            raise web.HTTPServiceUnavailable(reason="Music cog not loaded")

        def _do():
            q = getattr(mc, "queue", None)
            if q is None or index < 0 or index >= len(q):
                return None
            return q.pop(index)

        removed = await self._mutate_queue(mc, _do)
        if removed is None:
            return web.json_response(
                {"success": False, "reason": "Invalid queue index.",
                 **self._music_state(mc, self._voice_client())},
                status=400,
            )
        return web.json_response({
            "success": True,
            "removed": removed.get("title", "?"),
            **self._music_state(mc, self._voice_client()),
        })

    async def handle_music_queue_move(self, request: web.Request) -> web.Response:
        """Move a queue item from one 0-based position to another (reorder)."""
        await self._resolve_user(request, None, require_user=False)
        body = await self._read_json(request)
        src = self._coerce_int(body.get("from"), field="from")
        dst = self._coerce_int(body.get("to"), field="to")
        mc = self.bot.get_cog("Music")
        if mc is None:
            raise web.HTTPServiceUnavailable(reason="Music cog not loaded")

        def _do():
            q = getattr(mc, "queue", None)
            if q is None:
                return False
            n = len(q)
            if src < 0 or src >= n or dst < 0 or dst >= n:
                return False
            if src == dst:
                return True
            q.insert(dst, q.pop(src))
            return True

        ok = await self._mutate_queue(mc, _do)
        if not ok:
            return web.json_response(
                {"success": False, "reason": "Invalid queue index.",
                 **self._music_state(mc, self._voice_client())},
                status=400,
            )
        return web.json_response({
            "success": True,
            **self._music_state(mc, self._voice_client()),
        })

    async def handle_networth(self, request: web.Request) -> web.Response:
        """Total net worth: wallet + bank + bonds + live investment values.

        Powers the Activity's bank/net-worth view. Read-only; uses the Economy
        cog's existing net-worth computation (which may fetch live prices).
        """
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        eco = self._require_economy()
        net_worth = await eco.compute_user_net_worth(uid)
        return web.json_response({"user_id": uid, "net_worth": net_worth})

    async def handle_portfolio(self, request: web.Request) -> web.Response:
        """Bank balance + raw investment positions for the Activity bank view.

        Returns positions at cost basis (no live price fetch) — the client can
        call ``/networth`` separately for the live-valued total. Read-only.
        """
        claimed = self._parse_user_id(request.match_info.get("user_id"))
        uid, _, _ = await self._resolve_user(request, claimed)
        eco = self._require_economy()
        ledger = eco.ledger
        return web.json_response({
            "user_id": uid,
            "bank_balance": ledger.get_bank_balance(uid),
            "bonds": ledger.get_active_bonds(uid),
            "stocks": ledger.get_stock_positions(uid),
            "crypto": ledger.get_crypto_positions(uid),
            "commodities": ledger.get_commodity_positions(uid),
            "index_funds": ledger.get_index_fund_positions(uid),
        })

    # ── bank (wallet <-> bank) ──────────────────────────────────────────
    async def _bank_amount(self, body: dict) -> int:
        try:
            amount = int(body.get("amount"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="amount must be an integer")
        if amount <= 0:
            raise web.HTTPBadRequest(reason="amount must be positive")
        return amount

    async def handle_bank_deposit(self, request: web.Request) -> web.Response:
        """Move Bucks from wallet into the bank. Delegates to Economy.deposit_funds."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        eco = self._require_economy()
        amount = await self._bank_amount(body)
        idem_key = body.get("idempotency_key")

        async with self._txn_lock:
            cache_key = f"deposit:{idem_key}" if idem_key else None
            if cache_key and cache_key in self._idempotency:
                return web.json_response(self._idempotency[cache_key])

            result = await eco.deposit_funds(uid, amount, identity)
            status = 200 if result.get("success") else 402
            if result.get("success") and cache_key:
                self._remember(cache_key, result)
            return web.json_response(result, status=status)

    async def handle_bank_withdraw(self, request: web.Request) -> web.Response:
        """Move Bucks from the bank back to wallet. Delegates to Economy.withdraw_funds."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        eco = self._require_economy()
        amount = await self._bank_amount(body)
        idem_key = body.get("idempotency_key")

        async with self._txn_lock:
            cache_key = f"withdraw:{idem_key}" if idem_key else None
            if cache_key and cache_key in self._idempotency:
                return web.json_response(self._idempotency[cache_key])

            result = await eco.withdraw_funds(uid, amount, identity)
            if result.get("success"):
                status = 200
            elif result.get("on_cooldown"):
                status = 429
            else:
                status = 402
            if result.get("success") and cache_key:
                self._remember(cache_key, result)
            return web.json_response(result, status=status)

    # ── investments (bank-funded; delegate to the Economy cog) ──────────
    @staticmethod
    def _invest_status(result: dict) -> int:
        if result.get("success"):
            return 200
        return 402 if "insufficient" in str(result.get("reason", "")).lower() else 400

    async def handle_stock_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        eco = self._require_economy()
        result = await eco.buy_stock_shares(uid, body.get("ticker"), body.get("shares"))
        return web.json_response(result, status=self._invest_status(result))

    async def handle_stock_sell(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        eco = self._require_economy()
        result = await eco.sell_stock_position(uid, body.get("position_id"))
        return web.json_response(result, status=self._invest_status(result))

    async def handle_bond_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        eco = self._require_economy()
        result = await eco.buy_bond(uid, body.get("bond_type"), body.get("amount"))
        return web.json_response(result, status=self._invest_status(result))

    async def handle_commodity_buy(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        eco = self._require_economy()
        result = await eco.buy_commodity_asset(uid, body.get("asset"), body.get("amount"))
        return web.json_response(result, status=self._invest_status(result))

    async def handle_commodity_sell(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        eco = self._require_economy()
        result = await eco.sell_commodity_position(uid, body.get("position_id"))
        return web.json_response(result, status=self._invest_status(result))

    async def handle_tickers(self, request: web.Request) -> web.Response:
        """Ticker/commodity suggestions for bank-view autocomplete.

        ``?kind=stock|commodity&q=<query>``. Read-only; any authenticated caller.
        """
        await self._resolve_user(request, None, require_user=False)
        kind = request.query.get("kind", "stock").lower()
        q = request.query.get("q", "").strip().lower()
        if kind == "commodity":
            items = [
                {"value": key, "label": f"{info.get('name', key)} ({info.get('ticker', '')})"}
                for key, info in COMMODITY_ASSETS.items()
            ]
        else:
            items = [{"value": t, "label": t} for t in POPULAR_STOCKS]
        if q:
            items = [i for i in items if q in i["value"].lower() or q in i["label"].lower()]
        return web.json_response({"kind": kind, "tickers": items[:25]})

    # ── driving sim leaderboard ─────────────────────────────────────────
    async def handle_drive_score(self, request: web.Request) -> web.Response:
        """Submit a completed lap; kept only if it beats the user's best."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        username = None
        if identity:
            username = identity.get("username")
        if not username:
            username = body.get("username") or self._known_name(uid) or f"user{uid}"
        track = str(body.get("track", "oval"))
        try:
            time_ms = int(body.get("time_ms"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="time_ms must be an integer")

        result = await self.scores.submit_lap(uid, username, track, time_ms)
        status = 200 if result.get("accepted") else 400
        return web.json_response(result, status=status)

    async def handle_coinflip(self, request: web.Request) -> web.Response:
        """Server-authoritative coin flip. The bot owns the RNG and does the
        deduct + payout atomically, so the client cannot dictate the outcome.

        Body: ``{choice: "heads"|"tails", bet: int}`` (+ user_id in trusted mode).
        """
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()

        choice = str(body.get("choice", "")).lower()
        if choice not in ("heads", "tails"):
            raise web.HTTPBadRequest(reason="choice must be 'heads' or 'tails'")
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response(
                    {"success": False, "reason": deduct.get("reason", "Insufficient funds.")},
                    status=402,
                )

            result = "heads" if secrets.randbelow(2) == 0 else "tails"
            won = result == choice
            # Gross-payout buff treatment, like the command coinflip (a curse
            # voids the whole 2x return; a luck charm scales it up).
            payout, buff = await self._apply_winnings_buffs(uid, bet * 2 if won else 0)
            net = payout - bet
            credit = await lb.server_leaderboard.modify_currency(uid, payout, allow_negative=True)

            await lb.server_leaderboard.record_game_result(uid, "visualcoinflip", won)
            audit = await lb._record_audited_transaction(
                user_id=uid,
                user_identity=identity,
                game_key="visualcoinflip",
                amount_delta=net,  # house profit = -net
                balance_before=deduct["previous_balance"],
                balance_after=credit["new_balance"],
                outcome="win" if won else "loss",
            )
            # Daily-challenge featured game → 25% win bonus. Coinflip settles
            # inline (not via _settle_simple), so apply the bonus explicitly.
            new_balance = credit["new_balance"]
            payload = {
                "success": True,
                "choice": choice,
                "result": result,
                "won": won,
                "bet": bet,
                "payout": payout,
                "net": net,
                "buff": buff,
                "new_balance": new_balance,
                "audit_id": audit.get("audit_id"),
            }
            if net > 0:
                bonus, post_bal = await self._apply_challenge_bonus(
                    uid, identity, "visualcoinflip", net)
                if bonus and post_bal is not None:
                    payload["new_balance"] = post_bal
                    payload["challenge_bonus"] = bonus
            return web.json_response(payload)

    async def handle_drive_leaderboard(self, request: web.Request) -> web.Response:
        """Top lap times for a track. Read-only; any authenticated caller."""
        await self._resolve_user(request, None, require_user=False)
        track = request.query.get("track", "oval")
        try:
            limit = int(request.query.get("limit", "10"))
        except ValueError:
            limit = 10
        return web.json_response({
            "track": track,
            "leaderboard": await self._clean_leaderboard_names(
                self.scores.get_leaderboard(track, limit)),
        })


    # ── Xtreme Hold'em (single-player vs house) ─────────────────────────
    @staticmethod
    def _xth_phase_tip(phase: str, hole: list, hcb_bet: int, hcb_mult: int,
                       community: list, ante: int = 0) -> str | None:
        """Per-phase strategy tip — the same advice the command table sends as
        ephemerals, from the one shared source (utils/xtreme_tips.py)."""
        return _xth_tips.phase_tip(phase, hole, community,
                                   hcb_bet=hcb_bet, hcb_mult=hcb_mult, ante=ante)

    @staticmethod
    def _xth_solo_showdown_tips(game) -> tuple[str, str]:
        """(recap, strategy) for a resolved solo game — mirrors the command's
        always-on 'What Happened' + opt-in strategy text."""
        res = game.result
        side = res.get("side") or {}
        return _build_showdown_tips(
            p_hand_name=res["player_rank"], d_hand_name=res["dealer_rank"],
            dealer_qualifies=res["dealer_qualifies"], won=res["outcome"] == "win",
            folded=res["outcome"] == "fold", play_bet=res.get("play_bet", 0),
            ante=game.ante, blind=game.blind, trips_bet=game.trips,
            spades_bet=game.spades, hcb_bet=game.hcb, hcb_mult=game.hcb_mult,
            spin_bet=game.spin,
            spin_triggered=bool(side.get("spin", {}).get("triggered")),
            player_cards=game.player,
            all_cards=game.player + game.dealer + game.community,
            community=game.community,
        )

    async def _apply_xth_buffs(self, uid: int, result: dict) -> tuple[int, dict | None]:
        """Xtreme Hold'em buff parity with the prefix command: the winnings
        multiplier scales a positive base net (Ante/X-tra/Play + Trips/HCB/
        Spadez) and the free Bonus Wheel payout, but never the Bonus Spin
        Xtreme (the command game pays that raw too). ``result`` is rewritten
        in place so client payloads show the effective amounts.
        Returns ``(effective_net, buff_info)``.
        """
        lb = self._require_lb()
        side = result.get("side") or {}
        spin_net = side.get("spin", {}).get("result", 0)
        wheel_bonus = side.get("wheel", {}).get("bonus", 0)
        base_net = result["net"] - spin_net - wheel_bonus
        if base_net <= 0 and wheel_bonus <= 0:
            return result["net"], None
        multiplier, sources = await lb._get_winnings_multiplier(uid)
        eff_base = lb._apply_multiplier(base_net, multiplier) if base_net > 0 else base_net
        eff_wheel = lb._apply_multiplier(wheel_bonus, multiplier) if wheel_bonus > 0 else wheel_bonus
        effective = eff_base + spin_net + eff_wheel
        if effective == result["net"]:
            return result["net"], None
        if wheel_bonus and eff_wheel != wheel_bonus:
            side["wheel"]["bonus"] = eff_wheel
        buff = {
            "multiplier": multiplier,
            "sources": sources,
            "amount_before": result["net"],
            "amount_after": effective,
        }
        result["net"] = effective
        result["buff"] = buff
        return effective, buff

    async def handle_xth_deal(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            ante = int(body.get("ante"))
            trips = int(body.get("trips", 0) or 0)
            hcb = int(body.get("hcb", 0) or 0)
            spades = int(body.get("spades", 0) or 0)
            spin = int(body.get("spin", 0) or 0)
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="ante/side bets must be integers")
        if ante <= 0 or min(trips, hcb, spades, spin) < 0:
            raise web.HTTPBadRequest(reason="ante must be positive, side bets non-negative")

        async with self._txn_lock:
            if uid in self.xth_games:
                raise web.HTTPConflict(reason="Finish your current hand first")
            # ante + blind (equal) + optional Trips/Hole-Card-Bonus/Spadez/Spin
            stake = ante * 2 + trips + hcb + spades + spin
            deduct = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            game = XtremeHoldemGame(ante, trips, hcb, spades, spin)
            tips = bool(body.get("tips"))
            self.xth_games[uid] = {"game": game, "identity": identity, "committed": stake, "tips": tips}
            payload = {"success": True, **game.state()}
            if tips:
                payload["tip"] = self._xth_phase_tip(
                    game.phase, game.player, game.hcb, game.hcb_mult,
                    game.visible_community(), game.ante,
                )
                payload["tip_stage"] = game.phase
            return web.json_response(payload)

    async def handle_xth_action(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        decision = str(body.get("decision", ""))

        async with self._txn_lock:
            entry = self.xth_games.get(uid)
            if not entry:
                raise web.HTTPBadRequest(reason="No active hand")
            game = entry["game"]

            # Play decisions commit additional chips first.
            if decision in ("play4", "play2", "play1"):
                if decision != PLAY_DECISION.get(game.phase):
                    raise web.HTTPBadRequest(reason="Invalid decision for this phase")
                play_bet = game.play_bet_for_phase()
                d = await lb.server_leaderboard.modify_currency(uid, -play_bet, allow_negative=False)
                if not d.get("success"):
                    return web.json_response({"success": False, "reason": "Insufficient funds for play bet."}, status=402)
                entry["committed"] += play_bet

            res = game.decide(decision)
            if not res.get("ok"):
                raise web.HTTPBadRequest(reason=res.get("error", "Invalid decision"))

            if game.resolved:
                committed = entry["committed"]
                # Recap is always-on (like the command's "What Happened");
                # strategy is gated behind the player's tips opt-in.
                recap, strategy = self._xth_solo_showdown_tips(game)
                net, buff = await self._apply_xth_buffs(uid, game.result)
                credit = await lb.server_leaderboard.modify_currency(uid, committed + net, allow_negative=True)
                outcome = "win" if net > 0 else ("loss" if net < 0 else "push")
                await lb.server_leaderboard.record_game_result(uid, "visualxtremeholdem", net > 0)
                audit = await lb._record_audited_transaction(
                    user_id=uid,
                    user_identity=entry["identity"],
                    game_key="visualxtremeholdem",
                    amount_delta=net,
                    balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"],
                    outcome=outcome,
                )
                self.xth_games.pop(uid, None)
                payload = {
                    "success": True, "new_balance": credit["new_balance"],
                    "audit_id": audit.get("audit_id"), "buff": buff,
                    "recap": recap or None, **game.state(),
                }
                if entry.get("tips"):
                    payload["strategy"] = strategy or None
                return web.json_response(payload)
            payload = {"success": True, **game.state()}
            if entry.get("tips"):
                payload["tip"] = self._xth_phase_tip(
                    game.phase, game.player, game.hcb, game.hcb_mult,
                    game.visible_community(), game.ante,
                )
                payload["tip_stage"] = game.phase
            return web.json_response(payload)

    # ── single-action wagering games (war/baccarat/roulette/keno/plinko) ─
    async def _play_simple(self, request: web.Request, game_key: str, run) -> web.Response:
        """Shared flow: auth → validate+run engine → deduct → settle+audit."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        result = run(bet, body)
        if isinstance(result, dict) and result.get("ok") is False:
            raise web.HTTPBadRequest(reason=result.get("error", "invalid bet"))

        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            nb, aid, buff = await self._settle_simple(uid, identity, game_key, result["net"], bet, result=result)
            return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **result})

    async def handle_war(self, request: web.Request) -> web.Response:
        return await self._play_simple(request, "visualwar", lambda bet, body: war_game.play(bet))

    async def handle_baccarat(self, request: web.Request) -> web.Response:
        return await self._play_simple(request, "visualbaccarat", lambda bet, body: baccarat_game.play(bet, str(body.get("side", ""))))

    async def handle_roulette(self, request: web.Request) -> web.Response:
        return await self._play_simple(request, "visualroulette", lambda bet, body: roulette_game.play(bet, str(body.get("bet_type", "")), body.get("value")))

    async def handle_keno(self, request: web.Request) -> web.Response:
        return await self._play_simple(request, "visualkeno", lambda bet, body: keno_game.play(bet, body.get("picks") or []))

    async def handle_plinko(self, request: web.Request) -> web.Response:
        return await self._play_simple(
            request, "visualplinko",
            lambda bet, body: plinko_game.play(bet, risk=str(body.get("risk", plinko_game.DEFAULT_RISK))))

    async def handle_craps(self, request: web.Request) -> web.Response:
        """Single-roll craps with multiple simultaneous bets. The wager is the
        SUM of all placed bets; can't reuse _play_simple (one `bet` field), so
        this mirrors its flow with a bets dict."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        v = craps_game.validate_bets(body.get("bets") or {})
        if not v["ok"]:
            raise web.HTTPBadRequest(reason=v["error"])
        total = v["total"]
        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -total, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            result = craps_game.play(v["bets"])
            nb, aid, buff = await self._settle_simple(
                uid, identity, "visualcraps", result["net"], total, result=result)
            return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **result})

    async def handle_scratch_tiers(self, request: web.Request) -> web.Response:
        """Tier catalogue for the scratch-card picker."""
        await self._resolve_user(request, None, require_user=False)
        return web.json_response({"tiers": scratch_game.tier_catalogue()})

    async def handle_scratch(self, request: web.Request) -> web.Response:
        """Buy + reveal a scratch card. The grid is pre-determined and the
        winnings settle now (server-authoritative); the client just animates
        the scratch-off. Winnings-buff treatment scales the positive net, like
        the !scratch command's profit scaling."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        tier = str(body.get("tier", "bronze"))
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")

        # Validate the card (tier + bet bounds) before taking any money.
        result = scratch_game.play(tier, bet)
        if not result.get("ok"):
            raise web.HTTPBadRequest(reason=result.get("error", "invalid card"))

        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            nb, aid, buff = await self._settle_simple(
                uid, identity, "visualscratch", result["net"], bet, result=result, profit_only=True)
            return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **result})

    # ── Mines (stateful) ─────────────────────────────────────────────────
    async def handle_mines_deal(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
            mines = int(body.get("mines", 5))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet/mines must be integers")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        async with self._txn_lock:
            if uid in self.mines_games:
                raise web.HTTPConflict(reason="Finish your current game first")
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            game = MinesGame(bet, mines)
            self.mines_games[uid] = {"game": game, "identity": identity}
            return web.json_response({"success": True, **game.state()})

    async def _mines_action(self, request: web.Request, fn) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        async with self._txn_lock:
            entry = self.mines_games.get(uid)
            if not entry:
                raise web.HTTPBadRequest(reason="No active game")
            game = entry["game"]
            res = fn(game, body)
            if not res.get("ok"):
                raise web.HTTPBadRequest(reason=res.get("error", "invalid"))
            if game.resolved:
                nb, aid, buff = await self._settle_simple(uid, entry["identity"], "visualmines", game.result["net"], game.bet, result=game.result)
                self.mines_games.pop(uid, None)
                return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **game.state()})
            return web.json_response({"success": True, **game.state()})

    async def handle_mines_reveal(self, request: web.Request) -> web.Response:
        return await self._mines_action(request, lambda g, body: g.reveal(int(body.get("idx", -1))))

    async def handle_mines_cashout(self, request: web.Request) -> web.Response:
        return await self._mines_action(request, lambda g, body: g.cash_out())

    # ── Forfeit an in-progress single-player game ────────────────────────
    # Maps the activity's game name -> (server-side game dict attr, audit key).
    # Forfeiting settles the held stake as a full loss so the money leaves the
    # "deducted but unresolved" limbo and is accounted exactly like a normal
    # loss. Used when a player leaves mid-hand (their cards are already dealt,
    # so refunding would let them peek-and-bail — a loss is the fair outcome).
    _FORFEITABLE_GAMES = {
        "blackjack":  ("bj_games", "visualblackjack"),
        "mines":      ("mines_games", "visualmines"),
        "highlow":    ("hl_games", "visualhighlow"),
        "videopoker": ("vp_games", "visualvideopoker"),
        "xtreme":     ("xth_games", "visualxtremeholdem"),
        "tower":      ("tower_games", "tower"),
    }

    @staticmethod
    def _forfeit_committed(game_name, entry) -> int:
        """Total chips the player has committed to the held hand."""
        if game_name == "xtreme":
            return int(entry["committed"])
        if game_name == "blackjack":
            return int(entry["game"].total_wagered)
        return int(entry["game"].bet)

    async def handle_game_forfeit(self, request: web.Request) -> web.Response:
        """Forfeit the caller's in-progress single-player hand: settle the held
        stake as a loss and clear it. Idempotent — succeeds with
        ``forfeited: False`` when there's no active hand (already resolved or
        never dealt), so the client can call it unconditionally on leave."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        game_name = str(body.get("game", ""))
        spec = self._FORFEITABLE_GAMES.get(game_name)
        if spec is None:
            raise web.HTTPBadRequest(reason="unknown game")
        attr, game_key = spec
        games = getattr(self, attr)
        async with self._txn_lock:
            entry = games.get(uid)
            if not entry:
                return web.json_response({"success": True, "forfeited": False})
            # A drawn video-poker hand has already banked its winnings. While
            # the double is only OFFERED, leaving just collects them (no
            # forfeit). But if the player already pressed Double and saw the
            # revealed dealer card (phase "double_pick"), bailing must resolve
            # that round as a LOSS — clawing back the at-risk winnings — so they
            # can't dodge an unfavourable dealer by leaving.
            if game_name == "videopoker" and getattr(entry["game"], "drawn", False):
                g = entry["game"]
                if getattr(g, "phase", "") == "double_pick":
                    atrisk = int(g.payout)
                    g.phase = "done"
                    g.double_cards = []
                    g.payout = 0
                    nb, aid, _ = await self._settle_simple(
                        uid, entry["identity"], game_key, -atrisk, 0,
                        apply_buffs=False, record=False)
                    games.pop(uid, None)
                    return web.json_response({
                        "success": True, "forfeited": True, "committed": atrisk,
                        "new_balance": nb, "audit_id": aid,
                    })
                games.pop(uid, None)
                return web.json_response({"success": True, "forfeited": False})
            committed = self._forfeit_committed(game_name, entry)
            nb, aid, _ = await self._settle_simple(uid, entry["identity"], game_key, -committed, committed)
            games.pop(uid, None)
        return web.json_response({
            "success": True, "forfeited": True, "committed": committed,
            "new_balance": nb, "audit_id": aid,
        })

    # ── Horse Race ───────────────────────────────────────────────────────
    async def handle_horses(self, request: web.Request) -> web.Response:
        """The horse roster (id/name/emoji/odds) for the betting UI."""
        await self._resolve_user(request, None, require_user=False)
        return web.json_response({"horses": horserace_game.HORSES})

    async def handle_horserace(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
            pick = int(body.get("pick"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet and pick must be integers")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")
        if pick not in horserace_game.HORSES_BY_ID:
            raise web.HTTPBadRequest(reason="unknown horse")

        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            result = horserace_game.race(bet, pick)
            nb, aid, buff = await self._settle_simple(uid, identity, "visualhorserace", result["net"], bet, result=result)
            return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **result})

    # ── Blackjack ───────────────────────────────────────────────────────
    async def _apply_winnings_buffs(self, uid: int, amount: int) -> tuple[int, dict | None]:
        """Buff parity with the prefix commands: scale a positive payout/profit
        by the player's winnings multiplier (🍀 luck charm, ☠️ curse,
        social-score and spam penalties, and the Lucky Hour pact via
        ``_apply_multiplier``).

        Returns ``(effective_amount, buff_info)``; ``buff_info`` is None when
        the amount was unchanged so responses only carry a ``buff`` payload
        when one actually applied. Non-positive amounts pass through untouched
        (a curse is only consumed when there are winnings to void).
        """
        if amount <= 0:
            return amount, None
        lb = self._require_lb()
        multiplier, sources = await lb._get_winnings_multiplier(uid)
        effective = lb._apply_multiplier(amount, multiplier)
        if effective == amount:
            return amount, None
        return effective, {
            "multiplier": multiplier,
            "sources": sources,
            "amount_before": amount,
            "amount_after": effective,
        }

    def _todays_challenge_game(self) -> str | None:
        """Today's daily-challenge game key from the Casino cog (rotates daily)."""
        casino = self.bot.get_cog("Casino")
        if casino is not None and hasattr(casino, "_get_daily_challenge_game"):
            try:
                return casino._get_daily_challenge_game()
            except Exception:
                return None
        return None

    async def _apply_challenge_bonus(self, uid, identity, game_key, net) -> tuple[int, int | None]:
        """25% win bonus when game_key is today's daily-challenge game — parity
        with the bot's !challenge boost. Returns (bonus, new_balance_or_None)."""
        if net <= 0:
            return 0, None
        challenge = self._todays_challenge_game()
        if not challenge:
            return 0, None
        # Activity casino keys are bare ("roulette") or "visual"-prefixed.
        bot_key = game_key[6:] if game_key.startswith("visual") else game_key
        if bot_key != challenge:
            return 0, None
        lb = self._require_lb()
        bonus = max(1, int(net * 0.25))
        credit = await lb.server_leaderboard.modify_currency(uid, bonus)
        try:
            await lb._record_audited_transaction(
                user_id=uid, user_identity=identity, game_key="daily_challenge_bonus",
                amount_delta=bonus, balance_before=credit["previous_balance"],
                balance_after=credit["new_balance"], outcome=f"bonus_{game_key}",
            )
        except Exception:
            logger.exception("Activity daily-challenge bonus audit failed")
        return bonus, credit["new_balance"]

    async def _settle_simple(self, uid, identity, game_key, net, committed, *,
                             result: dict | None = None, record: bool = True,
                             profit_only: bool = False, apply_buffs: bool = True):
        """Credit committed+net for a resolved single-player game and audit it.

        Buff parity with the prefix commands: by default the winnings
        multiplier scales the **gross return** (stake + winnings) whenever it
        is positive — the same ``raw_payout`` treatment the command games
        (roulette/slots/plinko/...) use. ``profit_only=True`` scales just a
        positive net instead (the command blackjack treatment, where a push
        refunds the stake unscaled). When ``result`` is given its ``net`` is
        rewritten in place so client payloads that spread the engine result
        show the effective amount. ``record=False`` skips the per-game
        win/loss stat and ``apply_buffs=False`` skips the multiplier (admin
        force-close refunds aren't games). Returns
        ``(new_balance, audit_id, buff_info)``.
        """
        lb = self._require_lb()
        buff = None
        if apply_buffs:
            if profit_only:
                net, buff = await self._apply_winnings_buffs(uid, net)
            else:
                gross, buff = await self._apply_winnings_buffs(uid, committed + net)
                if buff:
                    net = gross - committed
        if buff and result is not None:
            result["net"] = net
        credit = await lb.server_leaderboard.modify_currency(uid, committed + net, allow_negative=True)
        outcome = "win" if net > 0 else ("loss" if net < 0 else "push")
        if record:
            await lb.server_leaderboard.record_game_result(uid, game_key, net > 0)
        audit = await lb._record_audited_transaction(
            user_id=uid, user_identity=identity, game_key=game_key,
            amount_delta=net, balance_before=credit["previous_balance"],
            balance_after=credit["new_balance"], outcome=outcome,
        )
        new_balance = credit["new_balance"]
        # Daily-challenge featured game → 25% win bonus (real game wins only).
        if record and apply_buffs and net > 0:
            bonus, post_bal = await self._apply_challenge_bonus(uid, identity, game_key, net)
            if bonus and post_bal is not None:
                new_balance = post_bal
                if result is not None:
                    result["challenge_bonus"] = bonus
        return new_balance, audit.get("audit_id"), buff

    async def handle_bj_deal(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        async with self._txn_lock:
            if uid in self.bj_games:
                raise web.HTTPConflict(reason="Finish your current hand first")
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            game = BlackjackGame(bet)
            if game.resolved:  # natural blackjack
                nb, aid, buff = await self._settle_simple(uid, identity, "visualblackjack", game.result["net"], game.total_wagered, result=game.result, profit_only=True)
                return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **game.state()})
            self.bj_games[uid] = {"game": game, "identity": identity}
            return web.json_response({"success": True, **game.state()})

    async def handle_bj_action(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        action = str(body.get("action", ""))

        async with self._txn_lock:
            entry = self.bj_games.get(uid)
            if not entry:
                raise web.HTTPBadRequest(reason="No active hand")
            game = entry["game"]

            if action == "double":
                d = await lb.server_leaderboard.modify_currency(uid, -game.bet, allow_negative=False)
                if not d.get("success"):
                    return web.json_response({"success": False, "reason": "Insufficient funds to double."}, status=402)
                res = game.double()
            elif action == "split":
                if not game.can_split():
                    raise web.HTTPBadRequest(reason="Split not available")
                d = await lb.server_leaderboard.modify_currency(uid, -game.bet, allow_negative=False)
                if not d.get("success"):
                    return web.json_response({"success": False, "reason": "Insufficient funds to split."}, status=402)
                res = game.split()
            elif action == "insure":
                if not game.can_insure():
                    raise web.HTTPBadRequest(reason="Insurance not available")
                d = await lb.server_leaderboard.modify_currency(uid, -(game.bet // 2), allow_negative=False)
                if not d.get("success"):
                    return web.json_response({"success": False, "reason": "Insufficient funds for insurance."}, status=402)
                res = game.insure()
            elif action == "hit":
                res = game.hit()
            elif action == "stand":
                res = game.stand()
            else:
                raise web.HTTPBadRequest(reason="action must be hit/stand/double/split/insure")
            if not res.get("ok"):
                raise web.HTTPBadRequest(reason=res.get("error", "Invalid action"))

            if game.resolved:
                nb, aid, buff = await self._settle_simple(uid, entry["identity"], "visualblackjack", game.result["net"], game.total_wagered, result=game.result, profit_only=True)
                self.bj_games.pop(uid, None)
                return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **game.state()})
            return web.json_response({"success": True, **game.state()})

    # ── Slots ────────────────────────────────────────────────────────────
    async def handle_slots(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        async with self._txn_lock:
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            result = slots_game.spin(bet)
            nb, aid, buff = await self._settle_simple(uid, identity, "visualslots", result["net"], bet, result=result)
            return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **result})

    # ── High-Low ──────────────────────────────────────────────────────────
    async def handle_hl_deal(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        async with self._txn_lock:
            if uid in self.hl_games:
                raise web.HTTPConflict(reason="Finish your current round first")
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            game = HighLowGame(bet)
            self.hl_games[uid] = {"game": game, "identity": identity}
            return web.json_response({"success": True, **game.state()})

    async def handle_hl_guess(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        direction = str(body.get("direction", ""))

        async with self._txn_lock:
            entry = self.hl_games.get(uid)
            if not entry:
                raise web.HTTPBadRequest(reason="No active round")
            game = entry["game"]
            res = game.guess(direction)
            if not res.get("ok"):
                raise web.HTTPBadRequest(reason=res.get("error", "Invalid guess"))
            nb, aid, buff = await self._settle_simple(uid, entry["identity"], "visualhighlow", game.result["net"], game.bet, result=game.result)
            self.hl_games.pop(uid, None)
            return web.json_response({"success": True, "new_balance": nb, "audit_id": aid, "buff": buff, **game.state()})

    # ── Video Poker (single-player) ─────────────────────────────────────
    async def handle_vp_deal(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, identity, trusted = await self._resolve_user(request, claimed)
        if trusted:
            identity = self._identity_from(body, uid)
        lb = self._require_lb()
        try:
            bet = int(body.get("bet"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(reason="bet must be an integer")
        if bet <= 0:
            raise web.HTTPBadRequest(reason="bet must be positive")

        variant = str(body.get("variant", "jacks"))
        async with self._txn_lock:
            if uid in self.vp_games:
                raise web.HTTPConflict(reason="Finish your current hand first")
            deduct = await lb.server_leaderboard.modify_currency(uid, -bet, allow_negative=False)
            if not deduct.get("success"):
                return web.json_response({"success": False, "reason": "Insufficient funds."}, status=402)
            game = VideoPokerGame(bet, variant=variant)
            self.vp_games[uid] = {"game": game, "identity": identity}
            return web.json_response({"success": True, **game.state()})

    async def handle_vp_draw(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        holds = body.get("holds") or []

        async with self._txn_lock:
            entry = self.vp_games.get(uid)
            if not entry:
                raise web.HTTPBadRequest(reason="No active hand")
            game = entry["game"]
            res = game.draw(holds)
            if not res.get("ok"):
                raise web.HTTPBadRequest(reason=res.get("error", "Invalid draw"))

            payout = game.result["payout"]
            net = game.result["net"]
            stake = payout - net  # the bet, already deducted at deal
            # Gross-payout buff treatment, like the command video poker.
            payout, buff = await self._apply_winnings_buffs(uid, payout)
            if buff:
                net = payout - stake
                game.result["net"] = net
                game.result["payout"] = payout
            credit = await lb.server_leaderboard.modify_currency(uid, payout, allow_negative=True)
            outcome = "win" if net > 0 else ("loss" if net < 0 else "push")
            await lb.server_leaderboard.record_game_result(uid, "visualvideopoker", net > 0)
            audit = await lb._record_audited_transaction(
                user_id=uid,
                user_identity=entry["identity"],
                game_key="visualvideopoker",
                amount_delta=net,
                balance_before=credit["previous_balance"],
                balance_after=credit["new_balance"],
                outcome=outcome,
            )
            # Keep the game alive for a Double-or-Nothing decision; the winnings
            # (game.payout) are already banked. Sync the at-risk amount to the
            # buffed payout so doubling doubles the real (buffed) winnings.
            if game.can_double():
                game.payout = payout
            else:
                self.vp_games.pop(uid, None)
            return web.json_response({
                "success": True, "new_balance": credit["new_balance"],
                "audit_id": audit.get("audit_id"), "buff": buff, **game.state(),
            })

    async def handle_vp_double(self, request: web.Request) -> web.Response:
        """Double-or-Nothing after a winning draw. action: start | pick | collect.
        The base winnings are already banked; this risks/grows them. No buffs on
        the double (parity with the command), and it doesn't re-record win/loss
        stats — only audits the currency delta."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        action = str(body.get("action", ""))

        async with self._txn_lock:
            entry = self.vp_games.get(uid)
            if not entry:
                raise web.HTTPBadRequest(reason="No hand awaiting a double")
            game = entry["game"]

            if action == "start":
                res = game.start_double()
                if not res.get("ok"):
                    raise web.HTTPBadRequest(reason=res.get("error", "Can't double now"))
                return web.json_response({"success": True, **game.state()})

            if action == "collect":
                res = game.collect()
                if not res.get("ok"):
                    raise web.HTTPBadRequest(reason=res.get("error", "Nothing to collect"))
                self.vp_games.pop(uid, None)
                bal = await lb.server_leaderboard.get_user_stats(uid)
                return web.json_response({"success": True, "new_balance": bal.get("currency"), **game.state()})

            if action == "pick":
                res = game.double_pick(body.get("index"))
                if not res.get("ok"):
                    raise web.HTTPBadRequest(reason=res.get("error", "Invalid pick"))
                delta = int(res["delta"])
                new_balance = None
                audit_id = None
                if delta != 0:
                    credit = await lb.server_leaderboard.modify_currency(uid, delta, allow_negative=True)
                    new_balance = credit["new_balance"]
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity=entry["identity"],
                        game_key="visualvideopoker", amount_delta=delta,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"],
                        outcome=f"double_{res['outcome']}",
                    )
                    audit_id = audit.get("audit_id")
                if new_balance is None:
                    bal = await lb.server_leaderboard.get_user_stats(uid)
                    new_balance = bal.get("currency")
                if not res["continues"]:
                    self.vp_games.pop(uid, None)
                return web.json_response({
                    "success": True, "new_balance": new_balance, "audit_id": audit_id,
                    "double_result": {
                        "outcome": res["outcome"], "dealer": res["dealer"],
                        "player": res["player"], "picked_index": res["picked_index"],
                    },
                    **game.state(),
                })

            raise web.HTTPBadRequest(reason="unknown action")

    # ── realtime poker (WebSocket) ──────────────────────────────────────
    async def _poker_auth(self, request: web.Request, join: dict):
        """Authenticate a poker WS join → (uid, name) or None.

        Browsers can't set WS headers, so real-Discord clients send their token
        in the join message; mock-dev clients ride the Vite proxy which injects
        the shared secret on the upgrade request.
        """
        header = request.headers.get("Authorization", "")
        if self._secret and header == f"Bearer {self._secret}":
            try:
                uid = int(join.get("user_id"))
            except (TypeError, ValueError):
                return None
            return uid, (join.get("name") or self._known_name(uid) or f"P{uid}")
        token = join.get("token")
        if token:
            ident = await self._fetch_discord_identity(token)
            if ident:
                iuid = ident["user_id"]
                return iuid, (ident.get("username") or self._known_name(iuid) or f"P{iuid}")
        return None

    async def _poker_broadcast(self) -> None:
        for pid, conn in list(self.poker_conns.items()):
            try:
                await conn["ws"].send_json(self.poker_table.state_for(pid))
            except Exception:
                pass

    async def handle_poker_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws

        pid = None
        try:
            # First message must be the join.
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.send_json({"type": "error", "error": "Expected join"})
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                buyin = int(first.get("buyin", 0))
            except (TypeError, ValueError):
                buyin = 0
            if buyin <= 0:
                await ws.send_json({"type": "error", "error": "buyin must be positive"})
                await ws.close()
                return ws

            async with self.poker_lock:
                # Reconnect / second tab for an already-seated player: rebind
                # to the existing seat instead of deducting a second buy-in
                # and creating a duplicate seat.
                existing = await self._mp_reconnect(self.poker_conns, uid, ws)
                if existing is not None:
                    pid = existing
                    await self._poker_broadcast()
                else:
                    # Deduct the buy-in from the player's Bucks before seating.
                    deduct = await lb.server_leaderboard.modify_currency(uid, -buyin, allow_negative=False)
                    if not deduct.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for buy-in"})
                        await ws.close()
                        return ws
                    self._poker_seat_seq += 1
                    pid = f"seat{self._poker_seat_seq}"
                    self.poker_conns[pid] = {"ws": ws, "uid": uid, "name": name, "buyin": buyin}
                    self.poker_table.seat(pid, name, uid, buyin)
                    if self.poker_table.can_start() and self.poker_table.phase == "waiting":
                        self.poker_table.start_hand()
                    await self._poker_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.poker_lock:
                    if mtype == "action":
                        self.poker_table.act(pid, str(data.get("action")), int(data.get("amount", 0) or 0))
                    elif mtype == "start":
                        if self.poker_table.can_start():
                            self.poker_table.start_hand()
                    elif mtype == "leave":
                        break
                    await self._poker_broadcast()
        except Exception:
            logger.exception("Poker WS error")
        finally:
            if pid is not None:
                await self._poker_cashout(pid, ws)
        return ws

    async def _poker_cashout(self, pid: str, ws=None) -> None:
        """Remove a seat, return its remaining stack to Bucks, audit the net."""
        async with self.poker_lock:
            # If a reconnect took over this seat, the live conn is a different
            # socket — this stale socket must not cash the seat out.
            if ws is not None and self.poker_conns.get(pid, {}).get("ws") is not ws:
                return
            conn = self.poker_conns.pop(pid, None)
            seat = self.poker_table.get(pid)
            stack = seat["stack"] if seat else 0
            self.poker_table.unseat(pid)
            lb = self.lb
            if conn and lb is not None:
                uid, buyin = conn["uid"], conn["buyin"]
                credit = await lb.server_leaderboard.modify_currency(uid, stack, allow_negative=True)
                net = stack - buyin
                try:
                    await lb._record_audited_transaction(
                        user_id=uid,
                        user_identity={"username": conn["name"]},
                        game_key="visualpoker",
                        amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"],
                        outcome="win" if net > 0 else ("loss" if net < 0 else "push"),
                    )
                except Exception:
                    logger.exception("Poker cashout audit failed")
            await self._poker_broadcast()


    # ── multiplayer Xtreme Hold'em (WebSocket) ──────────────────────────
    def _xt_attach_tips(self, st: dict, pid: str) -> None:
        """Attach this player's private tip/recap/strategy to their state payload
        (same text the command game delivers via ephemerals)."""
        seat = self.xt_table.get(pid)
        if not seat or not seat["in_hand"]:
            return
        stage = self.xt_table.stage
        if stage in ("preflop", "flop", "river") and seat["tips"]:
            # The table hands back a LOCKED tip for a seat that has already
            # committed — the read it was looking at when it put the money
            # down — and the live one for a seat still to act. Without that
            # the 4x advice would be overwritten by flop/river advice the
            # player can no longer act on.
            tip, tip_stage, locked = self.xt_table.tip_for(pid)
            st["your_tip"] = tip
            st["your_tip_stage"] = tip_stage
            st["your_tip_locked"] = locked
        elif stage == "showdown" and seat["result"]:
            res = seat["result"]
            side = res.get("side") or {}
            recap, strategy = _build_showdown_tips(
                p_hand_name=res["player_rank"], d_hand_name=res["dealer_rank"],
                dealer_qualifies=res["dealer_qualifies"], won=res["outcome"] == "win",
                folded=seat["folded"], play_bet=seat["play_bet"],
                ante=seat["ante"], blind=seat["blind"], trips_bet=seat["trips"],
                spades_bet=seat["spades"], hcb_bet=seat["hcb"], hcb_mult=seat["hcb_mult"],
                spin_bet=seat["spin"],
                spin_triggered=bool(side.get("spin", {}).get("triggered")),
                player_cards=seat["hole"],
                all_cards=seat["hole"] + self.xt_table.dealer + self.xt_table.community,
                community=self.xt_table.community,
            )
            st["your_recap"] = recap or None
            if seat["tips"]:
                st["your_strategy"] = strategy or None

    async def _xt_broadcast(self) -> None:
        for pid, conn in list(self.xt_conns.items()):
            try:
                st = self.xt_table.state_for(pid)
                self._xt_attach_tips(st, pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    async def _xt_start_hand(self) -> None:
        """Deduct each seat's ante+blind+trips+side bets (seats that can't afford sit out)."""
        # Antes come off BEFORE start_hand, so bail here rather than let
        # start_hand refuse the deal with everyone's money already taken.
        if not self.xt_table.can_deal():
            return
        lb = self.lb
        for seat in self.xt_table.players:
            if seat["ante"] <= 0:
                continue
            cost = seat["ante"] * 2 + seat["trips"] + seat["hcb"] + seat["spades"] + seat["spin"]
            d = await lb.server_leaderboard.modify_currency(seat["uid"], -cost, allow_negative=False)
            if not d.get("success"):
                seat["ante"] = 0  # sit this hand out
        self.xt_table.start_hand()
        self._xt_settled_hand = None

    async def _xt_settle_if_done(self) -> None:
        if self.xt_table.stage != "showdown" or self._xt_settled_hand == self.xt_table.hand_no:
            return
        self._xt_settled_hand = self.xt_table.hand_no
        lb = self.lb
        for seat in self.xt_table.players:
            if not seat["in_hand"] or not seat["result"]:
                continue
            net, _ = await self._apply_xth_buffs(seat["uid"], seat["result"])
            credit = await lb.server_leaderboard.modify_currency(
                seat["uid"], seat["committed"] + net, allow_negative=True
            )
            outcome = "win" if net > 0 else ("loss" if net < 0 else "push")
            await lb.server_leaderboard.record_game_result(seat["uid"], "visualxtremeholdem", net > 0)
            audit = await lb._record_audited_transaction(
                user_id=seat["uid"], user_identity={"username": seat["name"]},
                game_key="visualxtremeholdem", amount_delta=net,
                balance_before=credit["previous_balance"], balance_after=credit["new_balance"],
                outcome=outcome,
            )
            seat["result"]["audit_id"] = audit.get("audit_id")

    async def handle_xtreme_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws

        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.send_json({"type": "error", "error": "Expected join"})
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                ante = int(first.get("ante", 0))
                trips = int(first.get("trips", 0) or 0)
                hcb = int(first.get("hcb", 0) or 0)
                spades = int(first.get("spades", 0) or 0)
                spin = int(first.get("spin", 0) or 0)
            except (TypeError, ValueError):
                ante, trips, hcb, spades, spin = 0, 0, 0, 0, 0
            if ante <= 0:
                await ws.send_json({"type": "error", "error": "ante must be positive"})
                await ws.close()
                return ws

            async with self.xt_lock:
                # Reconnect: rebind this uid's existing seat rather than
                # appending a duplicate (which would be charged its own ante
                # on the next deal).
                existing = await self._mp_reconnect(self.xt_conns, uid, ws)
                if existing is not None:
                    pid = existing
                else:
                    self._xt_seat_seq += 1
                    pid = f"xt{self._xt_seat_seq}"
                    self.xt_table.seat(pid, name, uid, ante, trips, hcb, spades, spin,
                                       tips=bool(first.get("tips")))
                    self.xt_conns[pid] = {"ws": ws, "uid": uid, "name": name}
                await self._xt_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.xt_lock:
                    if mtype == "setbet":
                        self.xt_table.set_bet(
                            pid, int(data.get("ante", 0) or 0), int(data.get("trips", 0) or 0),
                            int(data.get("hcb", 0) or 0), int(data.get("spades", 0) or 0),
                            int(data.get("spin", 0) or 0),
                        )
                    elif mtype == "settips":
                        self.xt_table.set_tips(pid, bool(data.get("on")))
                    elif mtype == "deal":
                        # can_deal() also refuses while anyone is still watching
                        # a bonus wheel — the button is disabled for that, but
                        # the table is the authority, not the button.
                        if self.xt_table.can_deal():
                            await self._xt_start_hand()
                    elif mtype == "wheeldone":
                        # This client's wheel queue has drained; stop holding the
                        # table for it.
                        self.xt_table.clear_wheel_hold(pid)
                    elif mtype == "decide":
                        seat = self.xt_table.get(pid)
                        decision = str(data.get("decision"))
                        can_decide = (
                            seat and self.xt_table.stage in ("preflop", "flop", "river")
                            and seat["in_hand"] and not seat["folded"]
                            and not seat["locked"] and not seat["decided"]
                        )
                        if decision == "play" and can_decide:
                            play_bet = self.xt_table.play_bet_for(seat)
                            d = await lb.server_leaderboard.modify_currency(uid, -play_bet, allow_negative=False)
                            if not d.get("success"):
                                try:
                                    await ws.send_json({"type": "error", "error": "Insufficient funds for play bet"})
                                except Exception:
                                    pass
                            else:
                                self.xt_table.decide(pid, "play")
                        else:
                            self.xt_table.decide(pid, decision)
                        await self._xt_settle_if_done()
                    elif mtype == "leave":
                        break
                    await self._xt_broadcast()
        except Exception:
            logger.exception("Xtreme WS error")
        finally:
            if pid is not None:
                async with self.xt_lock:
                    if self._mp_conn_owned(self.xt_conns, pid, ws):
                        self.xt_table.remove(pid)
                        self.xt_conns.pop(pid, None)
                        await self._xt_settle_if_done()
                        await self._xt_broadcast()
        return ws


    # ── multiplayer "Everyone Trivia" (WebSocket) ───────────────────────
    def _trivia_state_for(self, pid: str) -> dict:
        t = self.trivia_table
        players = [
            {"pid": p, "name": s["name"], "answered": p in t["answers"]}
            for p, s in t["seats"].items()
        ]
        st = {"state": t["state"], "round": t["round"], "you": pid, "players": players,
              "can_start": t["state"] in ("waiting", "results") and len(t["seats"]) >= 2}
        if t["state"] == "active" and t["q"]:
            q = t["q"]
            st["question"] = {"question": q["question"], "options": q["options"],
                              "category": q["category"], "difficulty": q["difficulty"], "reward": q["reward"]}
            st["answered"] = pid in t["answers"]
        if t["state"] == "results" and t["last"]:
            st["result"] = t["last"]
        return st

    async def _trivia_broadcast(self) -> None:
        for pid, seat in list(self.trivia_table["seats"].items()):
            try:
                await seat["ws"].send_json(self._trivia_state_for(pid))
            except Exception:
                pass

    async def _trivia_fetch_question(self):
        session = await self._client_session()
        async with session.get("https://opentdb.com/api.php?amount=1&type=multiple") as resp:
            data = await resp.json()
        q = data["results"][0]
        correct = html.unescape(q["correct_answer"])
        options = [correct] + [html.unescape(a) for a in q["incorrect_answers"]]
        random.shuffle(options)
        difficulty = q.get("difficulty", "easy")
        return {"question": html.unescape(q["question"]), "correct": correct, "options": options,
                "category": html.unescape(q.get("category", "")), "difficulty": difficulty,
                "reward": TRIVIA_REWARDS.get(difficulty, 50)}

    async def _trivia_start_round(self) -> None:
        try:
            q = await self._trivia_fetch_question()
        except Exception:
            return
        async with self.trivia_lock:
            self.trivia_table.update({"state": "active", "q": q, "answers": {}, "round": self.trivia_table["round"] + 1, "last": None})
            rnd = self.trivia_table["round"]
            await self._trivia_broadcast()
        self.bot.loop.create_task(self._trivia_timeout(rnd))

    async def _trivia_timeout(self, rnd: int) -> None:
        await asyncio.sleep(25)
        async with self.trivia_lock:
            if self.trivia_table["state"] == "active" and self.trivia_table["round"] == rnd:
                await self._trivia_resolve()

    async def _trivia_resolve(self) -> None:
        """Resolve the current round (assumes trivia_lock held). Rewards correct seats."""
        t = self.trivia_table
        q = t["q"]
        if not q:
            return
        lb = self.lb
        results = []
        for pid, seat in t["seats"].items():
            ans = t["answers"].get(pid)
            correct = ans == q["correct"]
            reward = q["reward"] if correct else 0
            buff = None
            if correct and lb is not None:
                try:
                    # Same buff treatment as the command everyone-trivia reward.
                    reward, buff = await self._apply_winnings_buffs(seat["uid"], reward)
                    credit = await lb.server_leaderboard.modify_currency(seat["uid"], reward)
                    await lb._record_audited_transaction(
                        user_id=seat["uid"], user_identity={"username": seat["name"]},
                        game_key="triviaall", amount_delta=reward,
                        balance_before=credit["previous_balance"], balance_after=credit["new_balance"], outcome="win",
                    )
                except Exception:
                    logger.exception("Trivia table reward failed")
            results.append({"pid": pid, "name": seat["name"], "answer": ans, "correct": correct, "reward": reward, "buff": buff})
        t["last"] = {"correct_answer": q["correct"], "results": results}
        t["state"] = "results"
        t["q"] = None
        await self._trivia_broadcast()

    async def handle_trivia_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            async with self.trivia_lock:
                # Reconnect: rebind this uid's seat rather than adding a
                # duplicate roster row (which could stall a round, since a
                # round resolves only once every seat has answered).
                existing = await self._mp_reconnect(self.trivia_table["seats"], uid, ws)
                if existing is not None:
                    pid = existing
                else:
                    self._trivia_seat_seq += 1
                    pid = f"tv{self._trivia_seat_seq}"
                    self.trivia_table["seats"][pid] = {"ws": ws, "uid": uid, "name": name}
                await self._trivia_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                if mtype == "start":
                    if self.trivia_table["state"] in ("waiting", "results") and len(self.trivia_table["seats"]) >= 2:
                        await self._trivia_start_round()
                elif mtype == "answer":
                    async with self.trivia_lock:
                        t = self.trivia_table
                        if t["state"] == "active" and pid not in t["answers"]:
                            t["answers"][pid] = str(data.get("answer", ""))
                            if all(p in t["answers"] for p in t["seats"]):
                                await self._trivia_resolve()
                            else:
                                await self._trivia_broadcast()
                elif mtype == "leave":
                    break
        except Exception:
            logger.exception("Trivia WS error")
        finally:
            if pid is not None:
                async with self.trivia_lock:
                    if self._mp_conn_owned(self.trivia_table["seats"], pid, ws):
                        self.trivia_table["seats"].pop(pid, None)
                        self.trivia_table["answers"].pop(pid, None)
                        if self.trivia_table["state"] == "active" and self.trivia_table["seats"] and \
                                all(p in self.trivia_table["answers"] for p in self.trivia_table["seats"]):
                            await self._trivia_resolve()
                        await self._trivia_broadcast()
        return ws

    # ── multiplayer Wavelength (WebSocket) ──────────────────────────────
    # Voice integration is intentionally MUTE-ONLY: the Psychic is server-muted
    # while writing the clue (both modes) and unmuted right after, so everyone
    # can stay in one voice channel without the clue-giver blurting the answer.
    # We do NOT move players to team channels — a Discord activity is bound to
    # the voice channel it was launched in, so move_to() would close the
    # activity for that player. All voice ops are best-effort (missing perms /
    # no guild / test stubs no-op). WAVELENGTH_VOICE_CATEGORY_ID is used only to
    # resolve which guild to act in.

    def _wl_guild(self):
        get_channel = getattr(self.bot, "get_channel", None)
        if not callable(get_channel):
            return None
        cat = get_channel(WAVELENGTH_VOICE_CATEGORY_ID)
        return getattr(cat, "guild", None)

    def _wl_member(self, uid: int):
        guild = self._wl_guild()
        return guild.get_member(uid) if guild else None

    async def _wl_sync(self) -> None:
        """Phase-transition hook (wl_lock held): runs after every WS action.
        Entering 'clue' starts the clue timer; the psychic stays muted in voice
        until guesses are locked (through the 'guessing' phase in FFA, so they
        can't slip the answer mid-guess), then everyone is unmuted."""
        t = self.wl_table
        key = (t.round_no, t.state)
        if key == self._wl_phase_key:
            return
        self._wl_phase_key = key
        # Clue timer only covers the clue-writing window.
        if t.state == "clue":
            self._wl_notice = None
            self._wl_clue_deadline = time.time() + WAVELENGTH_CLUE_SECONDS
            self._wl_cancel_clue_timer()
            try:
                self._wl_clue_task = asyncio.get_running_loop().create_task(
                    self._wl_clue_timeout(t.round_no))
            except RuntimeError:
                self._wl_clue_task = None  # no loop (sync tests)
        else:
            self._wl_clue_deadline = None
            self._wl_cancel_clue_timer()
        # Guess timer covers the guessing window — force-resolve if it expires so a
        # staller can't freeze the round (non-guessers score 0).
        if t.state == "guessing":
            self._wl_guess_deadline = time.time() + WAVELENGTH_GUESS_SECONDS
            self._wl_cancel_guess_timer()
            try:
                self._wl_guess_task = asyncio.get_running_loop().create_task(
                    self._wl_guess_timeout(t.round_no))
            except RuntimeError:
                self._wl_guess_task = None  # no loop (sync tests)
        else:
            self._wl_guess_deadline = None
            self._wl_cancel_guess_timer()
        # Mute window: keep the psychic muted until guesses are in. FFA adds the
        # 'guessing' phase so the clue-giver can't coach over voice while people
        # are still dialing in; teams mode only needs the clue-writing window.
        mute_states = ("clue", "guessing") if t.mode == "ffa" else ("clue",)
        if t.state in mute_states:
            await self._wl_mute_psychic()
        else:
            await self._wl_unmute_all()

    def _wl_cancel_clue_timer(self) -> None:
        if self._wl_clue_task is not None and not self._wl_clue_task.done():
            self._wl_clue_task.cancel()
        self._wl_clue_task = None

    def _wl_cancel_guess_timer(self) -> None:
        if self._wl_guess_task is not None and not self._wl_guess_task.done():
            self._wl_guess_task.cancel()
        self._wl_guess_task = None

    async def _wl_clue_timeout(self, round_no: int) -> None:
        await asyncio.sleep(WAVELENGTH_CLUE_SECONDS)
        async with self.wl_lock:
            t = self.wl_table
            psychic = t.psychic()
            if t.state == "clue" and t.round_no == round_no and t.skip_clue():
                self._wl_notice = "⏱ The Psychic ran out of time — round skipped."
                logger.info("Wavelength clue timer expired (round %s, psychic %s)",
                            round_no, psychic["name"] if psychic else "?")
                await self._wl_sync()
                await self._wl_broadcast()

    async def _wl_guess_timeout(self, round_no: int) -> None:
        await asyncio.sleep(WAVELENGTH_GUESS_SECONDS)
        async with self.wl_lock:
            t = self.wl_table
            if t.state == "guessing" and t.round_no == round_no and t.time_out_guessing():
                self._wl_notice = "⏱ Time's up — guesses locked. Anyone who didn't guess scored 0."
                logger.info("Wavelength guess timer expired (round %s)", round_no)
                await self._wl_settle_if_revealed()  # the forced resolve reaches reveal/gameover
                await self._wl_sync()
                await self._wl_broadcast()

    async def _wl_mute_psychic(self) -> None:
        psychic = self.wl_table.psychic()
        if not psychic:
            return
        member = self._wl_member(psychic["uid"])
        if member is None or getattr(member, "voice", None) is None:
            return
        try:
            await member.edit(mute=True, reason="Wavelength: psychic writes in silence")
            self._wl_muted.add(psychic["uid"])
        except Exception:
            logger.exception("Wavelength psychic mute failed (uid=%s)", psychic["uid"])

    async def _wl_unmute_all(self) -> None:
        for uid in list(self._wl_muted):
            member = self._wl_member(uid)
            try:
                if member is not None and getattr(member, "voice", None) is not None:
                    await member.edit(mute=False, reason="Wavelength: clue is out")
                    self._wl_muted.discard(uid)
                    self._wl_unmute_pending.discard(uid)
                else:
                    # Left voice while server-muted — the flag sticks for their
                    # next join, so clear it when they reconnect (listener below).
                    self._wl_muted.discard(uid)
                    self._wl_unmute_pending.add(uid)
            except Exception:
                logger.exception("Wavelength unmute failed (uid=%s)", uid)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after) -> None:
        # Clear a stale Wavelength server-mute the moment the player reconnects.
        if member.id in self._wl_unmute_pending and after and after.channel is not None:
            try:
                await member.edit(mute=False, reason="Wavelength: clearing stale mute")
                self._wl_unmute_pending.discard(member.id)
            except Exception:
                logger.exception("Wavelength pending unmute failed (uid=%s)", member.id)

    # Sentinel pid for spectators — never a real seat, so state_for() returns a
    # neutral view with no per-player secrets (verified per game).
    SPECTATOR_PID = "__spectator__"

    async def _spectate_broadcast(self, spectators: dict, game, *, extra: dict | None = None) -> None:
        """Send each spectator a neutral, no-secrets snapshot of the game."""
        if not spectators:
            return
        names = [s["name"] for s in spectators.values()]
        for sid, s in list(spectators.items()):
            try:
                st = game.state_for(self.SPECTATOR_PID)
                st["spectator"] = True
                st["spectators"] = names
                if extra:
                    st.update(extra)
                await s["ws"].send_json(st)
            except Exception:
                pass

    async def _spectator_wait(self, ws) -> None:
        """Block until the spectator sends 'leave' or disconnects. All other
        messages are ignored — spectators can't take game actions."""
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            try:
                if (msg.json() or {}).get("type") == "leave":
                    return
            except Exception:
                continue

    async def _wl_broadcast(self) -> None:
        t = self.wl_table
        names = [s["name"] for s in self.wl_spectators.values()]
        avatars = self._avatars_for(p["uid"] for p in t.players)
        extra: dict = {"spectators": names, "notice": self._wl_notice, "avatars": avatars}
        if t.state == "clue" and self._wl_clue_deadline:
            extra["clue_deadline"] = self._wl_clue_deadline
        if t.state == "guessing" and self._wl_guess_deadline:
            extra["guess_deadline"] = self._wl_guess_deadline
        for pid, conn in list(self.wl_conns.items()):
            try:
                st = t.state_for(pid)
                st["notice"] = self._wl_notice
                st["spectators"] = names
                st["avatars"] = avatars
                if t.state == "clue" and self._wl_clue_deadline:
                    st["clue_deadline"] = self._wl_clue_deadline
                if t.state == "guessing" and self._wl_guess_deadline:
                    st["guess_deadline"] = self._wl_guess_deadline
                await conn["ws"].send_json(st)
            except Exception:
                pass
        await self._spectate_broadcast(self.wl_spectators, t, extra=extra)

    async def _wl_settle_if_revealed(self) -> None:
        """Credit the round's house-funded rewards once per reveal/gameover
        (assumes wl_lock held). Rewards get the same buff treatment as trivia."""
        t = self.wl_table
        if t.state not in ("reveal", "gameover") or not t.last \
                or self._wl_settled_round == t.last["round_no"]:
            return
        self._wl_settled_round = t.last["round_no"]
        lb = self.lb
        if lb is None:
            return
        payees = list(t.last["results"])
        psychic = t.last.get("psychic")
        if psychic:
            payees.append(psychic)
        for row in payees:
            bucks = int(row.get("bucks", 0))
            won = bucks > 0
            try:
                if won:
                    bucks, buff = await self._apply_winnings_buffs(row["uid"], bucks)
                    row["bucks"] = bucks
                    row["buff"] = buff
                    credit = await lb.server_leaderboard.modify_currency(row["uid"], bucks)
                    await lb._record_audited_transaction(
                        user_id=row["uid"], user_identity={"username": row["name"]},
                        game_key="wavelength", amount_delta=bucks,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="win",
                    )
                await lb.server_leaderboard.record_game_result(row["uid"], "wavelength", won)
            except Exception:
                logger.exception("Wavelength reward settle failed (uid=%s)", row.get("uid"))
        # Race-to-10 match bonuses. Winners already appear in results, so just
        # credit + audit — no extra win/loss record.
        for row in t.last.get("bonuses", []):
            try:
                credit = await lb.server_leaderboard.modify_currency(row["uid"], int(row["bucks"]))
                await lb._record_audited_transaction(
                    user_id=row["uid"], user_identity={"username": row["name"]},
                    game_key="wavelength", amount_delta=int(row["bucks"]),
                    balance_before=credit["previous_balance"],
                    balance_after=credit["new_balance"], outcome="win",
                )
            except Exception:
                logger.exception("Wavelength bonus settle failed (uid=%s)", row.get("uid"))

    async def handle_wavelength_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            # ── Spectator: watch, don't play (no seat, no money, read-only) ──
            if first.get("spectate"):
                sid = None
                try:
                    async with self.wl_lock:
                        self._wl_seat_seq += 1
                        sid = f"wlspec{self._wl_seat_seq}"
                        self.wl_spectators[sid] = {"ws": ws, "name": name}
                        await self._wl_broadcast()
                    await self._spectator_wait(ws)
                finally:
                    if sid is not None:
                        async with self.wl_lock:
                            self.wl_spectators.pop(sid, None)
                            await self._wl_broadcast()
                return ws

            async with self.wl_lock:
                # Reconnect: if this Discord user already holds a seat, take it
                # over (rebind ws/pid) instead of appending a duplicate seat —
                # a duplicate inflates len(players) and breaks the psychic
                # rotation, which is the "skipping turns / role desync" symptom.
                existing = self.wl_table.pid_for_uid(uid)
                if existing is not None:
                    pid = existing
                    old = self.wl_conns.get(pid)
                    if old is not None and old["ws"] is not ws:
                        try:
                            await old["ws"].close()
                        except Exception:
                            pass
                else:
                    self._wl_seat_seq += 1
                    pid = f"wl{self._wl_seat_seq}"
                    self.wl_table.seat(pid, name, uid)
                self.wl_conns[pid] = {"ws": ws, "uid": uid, "name": name}
                await self._wl_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.wl_lock:
                    res = {"ok": True}
                    if mtype == "start":
                        if not self.wl_table.start_round():
                            res = {"ok": False, "error": "Can't start a round right now."}
                    elif mtype == "mode":
                        res = self.wl_table.set_mode(str(data.get("mode", "")))
                    elif mtype == "team":
                        res = self.wl_table.switch_team(pid)
                    elif mtype == "shuffle_teams":
                        res = self.wl_table.shuffle_teams()
                    elif mtype == "clue":
                        res = self.wl_table.submit_clue(pid, str(data.get("text", "")))
                    elif mtype == "reroll":
                        res = self.wl_table.reroll_card(pid)
                    elif mtype == "guess":
                        res = self.wl_table.submit_guess(pid, data.get("value"))
                    elif mtype == "dial":
                        # Live shared-dial move (teams) — high-frequency, no error spam.
                        self.wl_table.move_dial(pid, data.get("value"))
                    elif mtype == "lock":
                        res = self.wl_table.lock_dial(pid)
                    elif mtype == "counter":
                        res = self.wl_table.submit_counter(pid, data.get("side"))
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    # Reveal/gameover can be reached from guess, counter, lock
                    # or a leave — settle after every action, the guard is cheap.
                    await self._wl_settle_if_revealed()
                    await self._wl_sync()
                    await self._wl_broadcast()
        except Exception:
            logger.exception("Wavelength WS error")
        finally:
            if pid is not None:
                async with self.wl_lock:
                    # If a reconnect already took over this pid, the conn entry
                    # points at the new socket — leave the seat intact.
                    owned = self.wl_conns.get(pid, {}).get("ws") is ws
                    if owned:
                        self.wl_table.remove(pid)
                        self.wl_conns.pop(pid, None)
                        await self._wl_settle_if_revealed()
                    await self._wl_sync()
                    if owned and not self.wl_conns:
                        # Table emptied — stop the timers and clear any mute.
                        self._wl_cancel_clue_timer()
                        self._wl_cancel_guess_timer()
                        self._wl_clue_deadline = None
                        self._wl_guess_deadline = None
                        self._wl_notice = None
                        await self._wl_unmute_all()
                    await self._wl_broadcast()
        return ws

    # ── Gin Rummy (WebSocket: shared head-to-head room or private vs-AI) ─
    GR_AI_PID = "ai"

    async def _gr_broadcast(self, room: dict) -> None:
        for pid, conn in list(room["conns"].items()):
            try:
                st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["vs_ai"] = room["vs_ai"]
                st["names"] = {p: s["name"] for p, s in room["seats"].items()}
                st["settle"] = room["settle_info"].get(pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    def _gr_run_ai(self, room: dict) -> None:
        """Let the house AI act until it's the human's turn (vs-AI rooms)."""
        game = room["game"]
        guard = 0
        while game.phase not in ("waiting", "gameover") and guard < 200:
            if game.state_for(self.GR_AI_PID)["turn"] != self.GR_AI_PID:
                break
            gin_ai_take_turn(game, self.GR_AI_PID)
            guard += 1

    async def _gr_settle(self, room: dict, *, forfeit_pid: str | None = None) -> None:
        """Settle a finished (or forfeited) hand once. PvP pots settle raw
        (poker precedent — no buffs on other players' money); vs-AI wins are
        house-funded and get the winnings-buff treatment."""
        game = room["game"]
        if room["settled"] or (forfeit_pid is None and game.phase != "gameover"):
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        stake = room["stake"]
        if forfeit_pid is not None:
            winner_pid = next((p for p in room["seats"] if p != forfeit_pid), None)
            res = {"winner_uid": room["seats"][winner_pid]["uid"] if winner_pid else None,
                   "points": 0, "gin": False, "undercut": False, "forfeit": True}
        else:
            res = game.result() or {"winner_uid": None, "points": 0, "gin": False, "undercut": False}
        room["last_result"] = res
        for pid, seat in room["seats"].items():
            uid = seat["uid"]
            if uid == 0:  # the house AI doesn't get paid
                continue
            try:
                if res["winner_uid"] is None and forfeit_pid is None:
                    # Dead hand — refund the stake.
                    credit = await lb.server_leaderboard.modify_currency(uid, stake)
                    await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="ginrummy", amount_delta=0,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="push",
                    )
                    room["settle_info"][pid] = {"net": 0, "outcome": "push"}
                    continue
                won = res["winner_uid"] == uid
                if won:
                    gross = stake * 2
                    buff = None
                    if room["vs_ai"]:
                        # House-funded: 1.5x extra stake on gin, plus buffs.
                        if res.get("gin"):
                            gross += stake // 2
                        gross, buff = await self._apply_winnings_buffs(uid, gross)
                    credit = await lb.server_leaderboard.modify_currency(uid, gross)
                    net = gross - stake
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="ginrummy", amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"],
                        outcome="win_gin" if res.get("gin") else "win",
                    )
                    room["settle_info"][pid] = {"net": net, "outcome": "win",
                                                "buff": buff, "audit_id": audit.get("audit_id")}
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="ginrummy", amount_delta=-stake,
                        balance_before=bal, balance_after=bal,
                        outcome="forfeit" if forfeit_pid == pid else "loss",
                    )
                    room["settle_info"][pid] = {"net": -stake, "outcome": "loss",
                                                "audit_id": audit.get("audit_id")}
                await lb.server_leaderboard.record_game_result(uid, "ginrummy", won)
            except Exception:
                logger.exception("Gin rummy settle failed (uid=%s)", uid)

    async def handle_rummy_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        room_id = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            vs_ai = bool(first.get("vs_ai"))
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.gr_lock:
                room_id = f"ai{uid}" if vs_ai else "shared"
                room = self.gr_rooms.get(room_id)
                # Reconnect: rebind this uid's existing seat instead of being
                # locked out by the busy-guard (which for vs_ai rejects their
                # own private room outright).
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._gr_broadcast(room)
                else:
                    if room is not None and (vs_ai or len(room["conns"]) >= 2 or room["settled"]):
                        await ws.send_json({"type": "error", "error": "Table is busy — try again shortly."})
                        await ws.close()
                        return ws
                    if room is not None and room["stake"] != stake:
                        stake = room["stake"]  # second seat inherits the table stake
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._gr_seat_seq += 1
                    pid = f"gr{self._gr_seat_seq}"
                    if room is None:
                        room = {"game": GinRummyGame(), "stake": stake, "vs_ai": vs_ai,
                                "pot": 0, "conns": {}, "seats": {}, "settled": False,
                                "settle_info": {}, "last_result": None}
                        self.gr_rooms[room_id] = room
                        if vs_ai:
                            # AI seats first => AI deals, human acts first.
                            room["game"].seat(self.GR_AI_PID, "🤖 The House", 0)
                            room["seats"][self.GR_AI_PID] = {"uid": 0, "name": "🤖 The House"}
                    room["game"].seat(pid, name, uid)
                    room["seats"][pid] = {"uid": uid, "name": name}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    if vs_ai or len(room["conns"]) == 2:
                        if room["vs_ai"]:
                            room["pot"] = stake * 2  # the house matches the stake
                        room["game"].start_hand()
                        self._gr_run_ai(room)
                    await self._gr_broadcast(room)

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.gr_lock:
                    room = self.gr_rooms.get(room_id)
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if mtype == "take_upcard":
                        res = game.take_upcard(pid)
                    elif mtype == "pass_upcard":
                        res = game.pass_upcard(pid)
                    elif mtype == "draw":
                        res = game.draw(pid, str(data.get("source", "stock")))
                    elif mtype == "discard":
                        res = game.discard(pid, int(data.get("index", -1)),
                                           knock=bool(data.get("knock")))
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid move")})
                        except Exception:
                            pass
                    else:
                        if room["vs_ai"]:
                            self._gr_run_ai(room)
                        await self._gr_settle(room)
                    await self._gr_broadcast(room)
        except Exception:
            logger.exception("Rummy WS error")
        finally:
            if pid is not None and room_id is not None:
                async with self.gr_lock:
                    room = self.gr_rooms.get(room_id)
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        game = room["game"]
                        if not room["settled"]:
                            if game.phase == "waiting":
                                # Opponent never arrived — refund the stake.
                                try:
                                    await lb.server_leaderboard.modify_currency(
                                        room["seats"][pid]["uid"], room["stake"])
                                except Exception:
                                    logger.exception("Rummy waiting refund failed")
                                room["settled"] = True
                            else:
                                await self._gr_settle(room, forfeit_pid=pid)
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._gr_broadcast(room)
                        else:
                            self.gr_rooms.pop(room_id, None)
        return ws

    # ── Cribbage (WebSocket: shared 2-seat room, race to 121) ───────────
    async def _cb_broadcast(self) -> None:
        room = self.cb_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                if room["game"] is None:
                    st = {"phase": "waiting", "you": pid,
                          "players": [s["name"] for s in room["seats"].values()]}
                else:
                    st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    async def _cb_play_again(self) -> dict:
        """Rematch the same two players with a fresh deal (new stakes)."""
        def make_game(seats):
            g = CribbageGame(self.cb_room["stake"])
            for spid, seat in seats.items():
                g.seat(spid, seat["name"], seat["uid"])
            g.start_hand()
            return g
        return await self._mp_rematch_2p(self.cb_room, make_game)

    async def _cb_settle(self, *, forfeit_pid: str | None = None) -> None:
        """Winner takes the pot (PvP, settled raw); a skunk (loser < 91) earns
        a house-funded bonus of half the stake on top."""
        room = self.cb_room
        if not room or room["settled"]:
            return
        game = room["game"]
        res = game.result() if game is not None else None
        if forfeit_pid is None and res is None:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        stake = room["stake"]
        if forfeit_pid is not None:
            winner_pid = next((p for p in room["seats"] if p != forfeit_pid), None)
            res = {"winner_pid": winner_pid, "loser_pid": forfeit_pid,
                   "skunk": False, "forfeit": True}
        room["last_result"] = res
        for pid, seat in room["seats"].items():
            uid = seat["uid"]
            won = res.get("winner_pid") == pid
            try:
                if won:
                    gross = stake * 2 + (stake // 2 if res.get("skunk") else 0)
                    credit = await lb.server_leaderboard.modify_currency(uid, gross)
                    net = gross - stake
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="cribbage", amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"],
                        outcome="win_skunk" if res.get("skunk") else "win",
                    )
                    room["settle_info"][pid] = {"net": net, "outcome": "win",
                                                "audit_id": audit.get("audit_id")}
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="cribbage", amount_delta=-stake,
                        balance_before=bal, balance_after=bal,
                        outcome="forfeit" if forfeit_pid == pid else "loss",
                    )
                    room["settle_info"][pid] = {"net": -stake, "outcome": "loss",
                                                "audit_id": audit.get("audit_id")}
                await lb.server_leaderboard.record_game_result(uid, "cribbage", won)
            except Exception:
                logger.exception("Cribbage settle failed (uid=%s)", uid)

    async def handle_cribbage_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.cb_lock:
                room = self.cb_room
                # Reconnect: rebind this uid's seat instead of being blocked by
                # the busy-guard (which would lock a dropped player out and
                # orphan their stake in the running game).
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._cb_broadcast()
                else:
                    if room is not None and (len(room["conns"]) >= 2 or room["settled"]):
                        await ws.send_json({"type": "error", "error": "Table is busy — try again shortly."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]  # second seat inherits the table stake
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._cb_seat_seq += 1
                    pid = f"cb{self._cb_seat_seq}"
                    if room is None:
                        room = {"game": None, "stake": stake, "pot": 0, "conns": {},
                                "seats": {}, "settled": False, "settle_info": {},
                                "last_result": None}
                        self.cb_room = room
                    room["seats"][pid] = {"uid": uid, "name": name}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    if len(room["conns"]) == 2:
                        game = CribbageGame(room["stake"])
                        for spid, seat in room["seats"].items():
                            game.seat(spid, seat["name"], seat["uid"])
                        game.start_hand()
                        room["game"] = game
                    await self._cb_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.cb_lock:
                    room = self.cb_room
                    if room is None or room["game"] is None:
                        if mtype == "leave":
                            break
                        continue
                    game = room["game"]
                    res = {"ok": True}
                    if mtype == "play_again":
                        res = await self._cb_play_again()
                    elif mtype == "discard":
                        idx = data.get("indexes") or []
                        res = game.discard(pid, [int(i) for i in idx][:2])
                    elif mtype == "play":
                        res = game.play_card(pid, int(data.get("index", -1)))
                    elif mtype == "next":
                        # Advance from the show to the next hand (no-op if over).
                        if game.state_for(pid)["phase"] == "show":
                            game.start_hand()
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid move")})
                        except Exception:
                            pass
                    else:
                        await self._cb_settle()
                    await self._cb_broadcast()
        except Exception:
            logger.exception("Cribbage WS error")
        finally:
            if pid is not None:
                async with self.cb_lock:
                    room = self.cb_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        if not room["settled"]:
                            if room["game"] is None:
                                # Opponent never arrived — refund the stake.
                                try:
                                    await lb.server_leaderboard.modify_currency(
                                        room["seats"][pid]["uid"], room["stake"])
                                except Exception:
                                    logger.exception("Cribbage waiting refund failed")
                                room["settled"] = True
                            else:
                                await self._cb_settle(forfeit_pid=pid)
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._cb_broadcast()
                        else:
                            self.cb_room = None
        return ws

    # ── Risk (WebSocket: shared lobby -> conquest game, winner takes pot) ─
    def _risk_state_for(self, room: dict, pid: str) -> dict:
        """Per-connection Risk state (lobby dict before the game starts, else the
        game's own state_for). Works for a spectator sentinel pid too — the whole
        Risk board is public, so no secrets leak."""
        if room["game"] is None:
            return {
                "phase": "lobby", "you": pid,
                "stake": room["stake"],
                "seats": [{"pid": s["pid"], "name": s["name"], "is_ai": s["is_ai"], "uid": s.get("uid")}
                          for s in room["seats"]],
                "can_start": 2 <= len(room["seats"]) <= 5,
            }
        st = room["game"].state_for(pid)
        st["stake"] = room["stake"]
        st["pot"] = room["pot"]
        st["settle"] = room["settle_info"].get(pid)
        # Flag players who bailed (their seat plays on as AI) so the client can
        # pull them out of the active roster instead of showing a ghost.
        forfeited = room["forfeited"]
        for p in st.get("players", []):
            p["left"] = p.get("uid") in forfeited
        return st

    async def _risk_broadcast(self) -> None:
        room = self.risk_room
        if not room:
            return
        # Arm/refresh the idle deadline when a human's turn opens; clear it for
        # AI turns, the lobby, and gameover. Tied to turn_count so a player's own
        # actions (which re-broadcast) don't keep extending it.
        game = room.get("game")
        now = time.time()
        if game and not game.winner and not game.current_player()["is_ai"]:
            if room.get("_turn_no") != game.turn_count:
                room["_turn_no"] = game.turn_count
                room["turn_deadline"] = now + self.RISK_TURN_SECONDS
        else:
            room["turn_deadline"] = None
        deadline = room.get("turn_deadline")
        specs = room.get("spectators") or {}
        names = [s["name"] for s in specs.values()]
        avatars = self._avatars_for(s.get("uid") for s in room["seats"])
        for pid, conn in list(room["conns"].items()):
            try:
                st = self._risk_state_for(room, pid)
                st["spectators"] = names
                st["avatars"] = avatars
                st["server_now"] = now
                st["turn_deadline"] = deadline
                await conn["ws"].send_json(st)
            except Exception:
                pass
        for sid, s in list(specs.items()):
            try:
                st = self._risk_state_for(room, self.SPECTATOR_PID)
                st["spectator"] = True
                st["spectators"] = names
                st["avatars"] = avatars
                st["server_now"] = now
                st["turn_deadline"] = deadline
                await s["ws"].send_json(st)
            except Exception:
                pass

    # Per-turn idle limit: a backgrounded/idle human client can't wedge the
    # campaign — the watchdog auto-plays their turn as AI once this elapses.
    RISK_TURN_SECONDS = 90
    RISK_WATCHDOG_TICK = 10

    def _risk_run_ai(self) -> None:
        """Run AI turns (including forfeited seats) until a human is up. The
        guard is generous: after the last human leaves this must be able to
        drain a whole all-AI conquest to a winner (300 was too low and left
        games ending with no winner/payout)."""
        room = self.risk_room
        game = room and room.get("game")
        guard = 0
        while game and not game.winner and guard < 3000:
            cur = game.current_player()
            if not cur["is_ai"]:
                break
            game.take_ai_turn(cur["pid"])
            guard += 1

    async def _risk_watchdog(self, room: dict) -> None:
        """Skip an AFK human's turn so a backgrounded client (which still answers
        WS pings, so the heartbeat never closes it) can't freeze everyone.
        Bound to one room via identity so a later campaign can't be double-driven;
        self-terminates when that room is torn down or the game ends."""
        try:
            while True:
                await asyncio.sleep(self.RISK_WATCHDOG_TICK)
                async with self.risk_lock:
                    if self.risk_room is not room:
                        return  # this room was replaced/torn down
                    game = room.get("game")
                    if not game or game.winner:
                        return
                    dl = room.get("turn_deadline")
                    cur = game.current_player()
                    if dl and time.time() >= dl and not cur["is_ai"]:
                        game.take_ai_turn(cur["pid"])  # auto-play the idle turn
                        self._risk_run_ai()
                        await self._risk_settle()
                        await self._risk_broadcast()
        except asyncio.CancelledError:
            pass

    async def _risk_forfeit(self, pid: str) -> None:
        """A human left mid-game: their seat plays on as an AI, their stake is
        forfeited (audited immediately so the money trail is clean)."""
        room = self.risk_room
        game = room["game"]
        seat = next((s for s in room["seats"] if s["pid"] == pid), None)
        if seat is None or seat["uid"] in room["forfeited"]:
            return
        uid = seat["uid"]
        room["forfeited"].add(uid)
        player = next((p for p in game.players if p["pid"] == pid), None)
        if player is not None:
            player["is_ai"] = True
        lb = self.lb
        try:
            stats = await lb.server_leaderboard.get_user_stats(uid)
            bal = stats.get("currency", 0)
            await lb._record_audited_transaction(
                user_id=uid, user_identity={"username": seat["name"]},
                game_key="risk", amount_delta=-room["stake"],
                balance_before=bal, balance_after=bal, outcome="forfeit",
            )
            await lb.server_leaderboard.record_game_result(uid, "risk", False)
        except Exception:
            logger.exception("Risk forfeit audit failed (uid=%s)", uid)

    def _risk_back_to_lobby(self) -> dict:
        """Reset a finished campaign to the lobby, keeping the human players
        connected and seated (unpaid; AI seats dropped — the host re-adds
        them). Buy-ins are collected again at the next start."""
        room = self.risk_room
        if not room or room["game"] is None:
            return {"ok": False, "error": "No game."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the campaign first."}
        wd = room.get("watchdog")
        if wd and not wd.done():
            wd.cancel()
        room["watchdog"] = None
        room["seats"] = [{"pid": cpid, "name": conn["name"], "uid": conn["uid"],
                          "is_ai": False, "paid": False}
                         for cpid, conn in room["conns"].items()]
        room["game"] = None
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        room["last_result"] = None
        return {"ok": True}

    async def _risk_settle(self) -> None:
        """Winner takes the whole pot (every seat's stake; AI stakes are
        house-funded). PvP-style pot — settled raw, no buff multiplier."""
        room = self.risk_room
        game = room and room.get("game")
        if not room or room["settled"] or not game or not game.winner:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        res = game.result()
        room["last_result"] = res
        winner_uid = res["winner_uid"]
        house_won = winner_uid == 0 or winner_uid in room["forfeited"]
        for s in room["seats"]:
            uid = s["uid"]
            if uid == 0 or uid in room["forfeited"]:
                continue  # AI seats and forfeits (already audited) don't settle
            won = (not house_won) and uid == winner_uid
            try:
                if won:
                    credit = await lb.server_leaderboard.modify_currency(uid, room["pot"])
                    net = room["pot"] - room["stake"]
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": s["name"]},
                        game_key="risk", amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="win",
                    )
                    room["settle_info"][s["pid"]] = {"net": net, "outcome": "win",
                                                     "audit_id": audit.get("audit_id")}
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": s["name"]},
                        game_key="risk", amount_delta=-room["stake"],
                        balance_before=bal, balance_after=bal, outcome="loss",
                    )
                    room["settle_info"][s["pid"]] = {"net": -room["stake"], "outcome": "loss",
                                                     "audit_id": audit.get("audit_id")}
                await lb.server_leaderboard.record_game_result(uid, "risk", won)
            except Exception:
                logger.exception("Risk settle failed (uid=%s)", uid)

    async def handle_risk_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            # ── Spectator: watch a live campaign (no seat, no ante, read-only) ──
            if first.get("spectate"):
                sid = None
                try:
                    async with self.risk_lock:
                        room = self.risk_room
                        if room is None:
                            await ws.send_json({"type": "error", "error": "No Risk game to watch right now."})
                            await ws.close()
                            return ws
                        self._risk_seat_seq += 1
                        sid = f"rkspec{self._risk_seat_seq}"
                        room.setdefault("spectators", {})[sid] = {"ws": ws, "name": name}
                        await self._risk_broadcast()
                    await self._spectator_wait(ws)
                finally:
                    if sid is not None:
                        async with self.risk_lock:
                            room = self.risk_room
                            if room is not None:
                                (room.get("spectators") or {}).pop(sid, None)
                                await self._risk_broadcast()
                return ws

            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.risk_lock:
                room = self.risk_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # again / being locked out by the campaign-underway guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._risk_broadcast()
                else:
                    if room is not None and room["game"] is not None:
                        await ws.send_json({"type": "error", "error": "A campaign is already underway."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]  # later joiners inherit the lobby stake
                    total = len(room["seats"]) if room else 0
                    if total >= 5:
                        await ws.send_json({"type": "error", "error": "Lobby is full (5 seats)."})
                        await ws.close()
                        return ws
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._risk_seat_seq += 1
                    pid = f"rk{self._risk_seat_seq}"
                    if room is None:
                        room = {"game": None, "stake": stake, "pot": 0, "conns": {},
                                "seats": [], "settled": False, "settle_info": {},
                                "forfeited": set(), "last_result": None}
                        self.risk_room = room
                    room["seats"].append({"pid": pid, "name": name, "uid": uid, "is_ai": False, "paid": True})
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    await self._risk_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.risk_lock:
                    room = self.risk_room
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if game is None:
                        # ── lobby messages ───────────────────────────────
                        if mtype == "addai":
                            if len(room["seats"]) < 5:
                                self._risk_seat_seq += 1
                                n = len([s for s in room["seats"] if s["is_ai"]]) + 1
                                room["seats"].append({
                                    "pid": f"rk{self._risk_seat_seq}",
                                    "name": f"🤖 General {n}", "uid": 0, "is_ai": True,
                                })
                            else:
                                res = {"ok": False, "error": "Lobby is full (5 seats)."}
                        elif mtype == "removeai":
                            ai_seats = [s for s in room["seats"] if s["is_ai"]]
                            if ai_seats:
                                room["seats"].remove(ai_seats[-1])
                        elif mtype == "back_to_lobby":
                            res = self._risk_back_to_lobby()
                        elif mtype == "start":
                            if not 2 <= len(room["seats"]) <= 5:
                                res = {"ok": False, "error": "Need 2-5 seats to start."}
                            else:
                                res = await self._mp_charge_unpaid(room["seats"], room["stake"])
                            if res.get("ok"):
                                room["game"] = RiskGame([
                                    {"pid": s["pid"], "name": s["name"],
                                     "uid": s["uid"], "is_ai": s["is_ai"]}
                                    for s in room["seats"]
                                ])
                                # Every seat antes into the pot; AI stakes are
                                # matched by the house.
                                room["pot"] = room["stake"] * len(room["seats"])
                                # Idle-turn watchdog (anti-stuck) bound to this room.
                                if not room.get("watchdog"):
                                    room["watchdog"] = asyncio.create_task(self._risk_watchdog(room))
                                self._risk_run_ai()
                                await self._risk_settle()
                        elif mtype == "leave":
                            break
                    else:
                        # ── game messages ────────────────────────────────
                        if mtype == "place":
                            res = game.place(pid, str(data.get("territory", "")), int(data.get("n", 0)))
                        elif mtype == "attack":
                            res = game.attack(pid, str(data.get("frm", "")), str(data.get("to", "")),
                                              int(data.get("dice", 1)))
                        elif mtype == "occupy":
                            res = game.occupy(pid, int(data.get("n", 0)))
                        elif mtype == "end_attack":
                            res = game.end_attack(pid)
                        elif mtype == "fortify":
                            res = game.fortify(pid, str(data.get("frm", "")), str(data.get("to", "")),
                                               int(data.get("n", 0)))
                        elif mtype == "end_turn":
                            res = game.end_turn(pid)
                        elif mtype == "leave":
                            break
                        if res.get("ok"):
                            self._risk_run_ai()
                            await self._risk_settle()
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid move")})
                        except Exception:
                            pass
                    await self._risk_broadcast()
        except Exception:
            logger.exception("Risk WS error")
        finally:
            if pid is not None:
                async with self.risk_lock:
                    room = self.risk_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        if room["game"] is None and not room["settled"]:
                            # Lobby leave — refund only a seat that actually paid
                            # (after a return-to-lobby reset seats are unpaid).
                            seat = next((s for s in room["seats"] if s["pid"] == pid), None)
                            if seat is not None:
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Risk lobby refund failed")
                                room["seats"].remove(seat)
                        elif room["game"] is not None and not room["settled"]:
                            await self._risk_forfeit(pid)
                            self._risk_run_ai()
                            await self._risk_settle()
                        room["conns"].pop(pid, None)
                        humans_left = [s for s in room["seats"]
                                       if not s["is_ai"] and s["uid"] not in room["forfeited"]]
                        if room["conns"]:
                            await self._risk_broadcast()
                        elif room["game"] is not None or not humans_left or not room["seats"]:
                            for s in list((room.get("spectators") or {}).values()):
                                try:
                                    await s["ws"].close()
                                except Exception:
                                    pass
                            self.risk_room = None
        return ws

    # ── Bucks Royale (real-time twin-stick battle royale, winner takes all) ──
    # Server-authoritative: a fixed-timestep loop ticks the sim and broadcasts
    # snapshots that clients interpolate. Sim runs faster than the broadcast so
    # scheduler jitter is absorbed and bandwidth stays sane (~2.6KB × 8Hz × 20).
    ROYALE_SIM_HZ = 15
    ROYALE_BROADCAST_HZ = 12   # snappier bullet/position feedback for the shooter
    ROYALE_MAX_SEATS = 20

    def _rt_fire_send(self, holder: dict, data: dict) -> None:
        """Fire-and-forget a state frame to one client; drop the frame if its
        previous send hasn't drained yet (so a slow/backgrounded peer can't stall
        the game loop or pile up tasks). Keeps a strong task ref for the GC."""
        ws = holder.get("ws")
        if ws is None or holder.get("_sending"):
            return
        holder["_sending"] = True

        async def _go():
            try:
                await ws.send_json(data)
            except Exception:
                pass
            finally:
                holder["_sending"] = False

        t = asyncio.create_task(_go())
        self._rt_send_tasks.add(t)
        t.add_done_callback(self._rt_send_tasks.discard)

    def _royale_lobby_state(self, room: dict) -> dict:
        return {
            "phase": "lobby",
            "stake": room["stake"],
            "max_seats": self.ROYALE_MAX_SEATS,
            "seats": [{"pid": s["pid"], "name": s["name"], "is_ai": s["is_ai"], "uid": s.get("uid")}
                      for s in room["seats"]],
            "human_count": sum(1 for s in room["seats"] if not s["is_ai"]),
            "can_start": 2 <= len(room["seats"]) <= self.ROYALE_MAX_SEATS,
        }

    async def _royale_broadcast(self) -> None:
        room = self.royale_room
        if not room:
            return
        now = time.time()
        game = room.get("game")
        specs = room.get("spectators") or {}
        spec_names = [s["name"] for s in specs.values()]
        if game is None:
            base = self._royale_lobby_state(room)
            avatars = self._avatars_for(s.get("uid") for s in room["seats"])
            for pid, conn in list(room["conns"].items()):
                self._rt_fire_send(conn, {**base, "you": pid, "avatars": avatars,
                                          "spectators": spec_names, "server_now": now})
            for s in list(specs.values()):
                self._rt_fire_send(s, {**base, "spectator": True, "avatars": avatars,
                                       "spectators": spec_names, "server_now": now})
            return
        room["_seq"] = room.get("_seq", 0) + 1
        shared = game.snapshot()
        shared.update({
            "stake": room["stake"], "pot": room["pot"], "seq": room["_seq"],
            "server_now": now, "spectators": spec_names,
            "avatars": self._avatars_for(u for u in shared["uids"] if u),
        })
        for pid, conn in list(room["conns"].items()):
            self._rt_fire_send(conn, {**shared, **game.private_for(pid),
                                      "settle": room["settle_info"].get(pid)})
        for s in list(specs.values()):
            self._rt_fire_send(s, {**shared, "spectator": True, "you": None})

    async def _royale_watchdog(self, room: dict) -> None:
        """The real-time game loop. Bound to one room by identity; self-terminates
        when the room is torn down or the match settles (final frame sent once)."""
        try:
            room["last_tick"] = time.time()
            bcast_accum = 0.0
            interval = 1.0 / self.ROYALE_BROADCAST_HZ
            while True:
                await asyncio.sleep(1.0 / self.ROYALE_SIM_HZ)
                async with self.royale_lock:
                    if self.royale_room is not room:
                        return  # replaced / torn down
                    game = room.get("game")
                    now = time.time()
                    if game is None:
                        room["last_tick"] = now
                        continue
                    dt = now - room.get("last_tick", now)
                    room["last_tick"] = now
                    game.tick(dt)
                    if game.over:
                        await self._royale_settle()
                        await self._royale_broadcast()
                        return
                    bcast_accum += dt
                    if bcast_accum >= interval:
                        bcast_accum = 0.0
                        await self._royale_broadcast()
        except asyncio.CancelledError:
            pass

    async def _royale_forfeit(self, pid: str) -> None:
        """A human dropped mid-match: knock their fighter out and audit the lost
        buy-in immediately (clean money trail; the survivors play on)."""
        room = self.royale_room
        seat = next((s for s in room["seats"] if s["pid"] == pid), None)
        if seat is None or seat["uid"] == 0 or seat["uid"] in room["forfeited"]:
            return
        uid = seat["uid"]
        room["forfeited"].add(uid)
        game = room.get("game")
        if game is not None:
            game.eliminate(pid)
        lb = self.lb
        try:
            stats = await lb.server_leaderboard.get_user_stats(uid)
            bal = stats.get("currency", 0)
            await lb._record_audited_transaction(
                user_id=uid, user_identity={"username": seat["name"]},
                game_key="royale", amount_delta=-room["stake"],
                balance_before=bal, balance_after=bal, outcome="forfeit",
            )
            await lb.server_leaderboard.record_game_result(uid, "royale", False)
        except Exception:
            logger.exception("Royale forfeit audit failed (uid=%s)", uid)

    def _royale_back_to_lobby(self) -> dict:
        """Reset a finished match to the drop-in lobby, keeping the connected
        humans seated (unpaid; bots dropped — the host re-adds them). Buy-ins
        are collected again at the next start."""
        room = self.royale_room
        if not room or room["game"] is None:
            return {"ok": False, "error": "No game."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the match first."}
        wd = room.get("watchdog")
        if wd and not wd.done():
            wd.cancel()
        room["watchdog"] = None
        room["seats"] = [{"pid": cpid, "name": conn["name"], "uid": conn["uid"],
                          "is_ai": False, "paid": False}
                         for cpid, conn in room["conns"].items()]
        room["game"] = None
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        room["last_result"] = None
        return {"ok": True}

    async def _royale_settle(self) -> None:
        """Winner takes the whole pot. Pot = the sum of the HUMAN buy-ins (bots
        ante nothing — they're free opposition), so this is a house-neutral PvP
        pot paid to the best-finishing human. Settled raw, no buff multiplier."""
        room = self.royale_room
        game = room and room.get("game")
        if not room or room["settled"] or not game or not game.over:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        res = game.result()
        room["last_result"] = res
        winner_uid = res["winner_uid"]
        for s in room["seats"]:
            uid = s["uid"]
            if uid == 0 or uid in room["forfeited"]:
                continue  # bots and forfeits (already audited) don't settle
            won = winner_uid is not None and uid == winner_uid
            try:
                if won:
                    credit = await lb.server_leaderboard.modify_currency(uid, room["pot"])
                    net = room["pot"] - room["stake"]
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": s["name"]},
                        game_key="royale", amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="win",
                    )
                    room["settle_info"][s["pid"]] = {"net": net, "outcome": "win",
                                                     "audit_id": audit.get("audit_id")}
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": s["name"]},
                        game_key="royale", amount_delta=-room["stake"],
                        balance_before=bal, balance_after=bal, outcome="loss",
                    )
                    room["settle_info"][s["pid"]] = {"net": -room["stake"], "outcome": "loss",
                                                     "audit_id": audit.get("audit_id")}
                await lb.server_leaderboard.record_game_result(uid, "royale", won)
            except Exception:
                logger.exception("Royale settle failed (uid=%s)", uid)

    def _royale_add_bot(self, room: dict) -> None:
        self._royale_seat_seq += 1
        n = sum(1 for s in room["seats"] if s["is_ai"]) + 1
        room["seats"].append({"pid": f"ro{self._royale_seat_seq}",
                              "name": f"🤖 Bot {n}", "uid": 0, "is_ai": True})

    async def handle_royale_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            # ── Spectator: watch the live arena (no seat, no ante, read-only) ──
            if first.get("spectate"):
                sid = None
                try:
                    async with self.royale_lock:
                        room = self.royale_room
                        if room is None:
                            await ws.send_json({"type": "error", "error": "No Bucks Royale match to watch right now."})
                            await ws.close()
                            return ws
                        self._royale_seat_seq += 1
                        sid = f"rospec{self._royale_seat_seq}"
                        room.setdefault("spectators", {})[sid] = {"ws": ws, "name": name}
                        await self._royale_broadcast()
                    await self._spectator_wait(ws)
                finally:
                    if sid is not None:
                        async with self.royale_lock:
                            room = self.royale_room
                            if room is not None:
                                (room.get("spectators") or {}).pop(sid, None)
                                await self._royale_broadcast()
                return ws

            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.royale_lock:
                room = self.royale_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # again / being locked out by the match-underway guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._royale_broadcast()
                else:
                    if room is not None and room["game"] is not None:
                        await ws.send_json({"type": "error",
                                            "error": "A match is already underway — spectate or wait for the next drop."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]  # later joiners inherit the lobby buy-in
                    total = len(room["seats"]) if room else 0
                    if total >= self.ROYALE_MAX_SEATS:
                        await ws.send_json({"type": "error", "error": f"Lobby is full ({self.ROYALE_MAX_SEATS} fighters)."})
                        await ws.close()
                        return ws
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the buy-in."})
                        await ws.close()
                        return ws
                    self._royale_seat_seq += 1
                    pid = f"ro{self._royale_seat_seq}"
                    if room is None:
                        room = {"game": None, "stake": stake, "pot": 0, "conns": {},
                                "seats": [], "settled": False, "settle_info": {},
                                "forfeited": set(), "last_result": None, "spectators": {},
                                "watchdog": None, "last_tick": 0.0}
                        self.royale_room = room
                    room["seats"].append({"pid": pid, "name": name, "uid": uid, "is_ai": False, "paid": True})
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    await self._royale_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                # Hot path: movement/aim/fire intents apply silently — the game
                # loop owns the broadcast cadence, so input rate is decoupled.
                if mtype == "input":
                    async with self.royale_lock:
                        room = self.royale_room
                        game = room and room.get("game")
                        if game is not None:
                            mv = data.get("move") or [0, 0]
                            game.set_intent(
                                pid,
                                move=(mv[0] if len(mv) > 0 else 0, mv[1] if len(mv) > 1 else 0),
                                aim=float(data.get("aim", 0.0)),
                                firing=bool(data.get("firing")), dash=bool(data.get("dash")),
                            )
                    continue
                async with self.royale_lock:
                    room = self.royale_room
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if game is None:
                        # ── lobby messages ───────────────────────────────
                        if mtype == "addbot":
                            if len(room["seats"]) < self.ROYALE_MAX_SEATS:
                                self._royale_add_bot(room)
                            else:
                                res = {"ok": False, "error": f"Lobby is full ({self.ROYALE_MAX_SEATS})."}
                        elif mtype == "removebot":
                            bots = [s for s in room["seats"] if s["is_ai"]]
                            if bots:
                                room["seats"].remove(bots[-1])
                        elif mtype == "fillbots":
                            try:
                                target = int(data.get("count", self.ROYALE_MAX_SEATS))
                            except (TypeError, ValueError):
                                target = self.ROYALE_MAX_SEATS
                            target = max(len(room["seats"]), min(self.ROYALE_MAX_SEATS, target))
                            while len(room["seats"]) < target:
                                self._royale_add_bot(room)
                        elif mtype == "back_to_lobby":
                            res = self._royale_back_to_lobby()
                        elif mtype == "start":
                            if not 2 <= len(room["seats"]) <= self.ROYALE_MAX_SEATS:
                                res = {"ok": False, "error": "Need 2-20 fighters to drop in."}
                            else:
                                res = await self._mp_charge_unpaid(room["seats"], room["stake"])
                            if res.get("ok"):
                                humans = sum(1 for s in room["seats"] if not s["is_ai"])
                                room["game"] = RoyaleGame([
                                    {"pid": s["pid"], "name": s["name"],
                                     "uid": s["uid"], "is_ai": s["is_ai"]}
                                    for s in room["seats"]
                                ])
                                room["pot"] = room["stake"] * humans  # bots don't ante
                                room["last_tick"] = time.time()
                                if not room.get("watchdog"):
                                    room["watchdog"] = asyncio.create_task(self._royale_watchdog(room))
                        elif mtype == "leave":
                            break
                    else:
                        if mtype == "leave":
                            break
                        # in-match non-input messages are ignored (inputs handled above)
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid")})
                        except Exception:
                            pass
                    await self._royale_broadcast()
        except Exception:
            logger.exception("Royale WS error")
        finally:
            if pid is not None:
                async with self.royale_lock:
                    room = self.royale_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        if room["game"] is None and not room["settled"]:
                            # Lobby leave — refund only a seat that actually paid
                            # (after a return-to-lobby reset seats are unpaid).
                            seat = next((s for s in room["seats"] if s["pid"] == pid), None)
                            if seat is not None:
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Royale lobby refund failed")
                                room["seats"].remove(seat)
                        elif room["game"] is not None and not room["settled"]:
                            await self._royale_forfeit(pid)
                            await self._royale_settle()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._royale_broadcast()
                        else:
                            # Last human gone — tear down (watchdog exits, specs closed).
                            for s in list((room.get("spectators") or {}).values()):
                                try:
                                    await s["ws"].close()
                                except Exception:
                                    pass
                            self.royale_room = None
        return ws

    # ── Hide & Hunt (real-time asymmetric prop hunt, pot split by score) ─────
    # Same server-authoritative loop as Bucks Royale (sim faster than broadcast).
    PH_SIM_HZ = 12
    PH_BROADCAST_HZ = 8
    PH_MAX_SEATS = 12

    def _prophunt_lobby_state(self, room: dict) -> dict:
        return {
            "phase": "lobby",
            "stake": room["stake"],
            "max_seats": self.PH_MAX_SEATS,
            "seats": [{"pid": s["pid"], "name": s["name"], "is_ai": s["is_ai"], "uid": s.get("uid")}
                      for s in room["seats"]],
            "human_count": sum(1 for s in room["seats"] if not s["is_ai"]),
            "can_start": 2 <= len(room["seats"]) <= self.PH_MAX_SEATS,
        }

    async def _prophunt_broadcast(self) -> None:
        room = self.prophunt_room
        if not room:
            return
        now = time.time()
        game = room.get("game")
        specs = room.get("spectators") or {}
        spec_names = [s["name"] for s in specs.values()]
        if game is None:
            base = self._prophunt_lobby_state(room)
            avatars = self._avatars_for(s.get("uid") for s in room["seats"])
            for pid, conn in list(room["conns"].items()):
                self._rt_fire_send(conn, {**base, "you": pid, "avatars": avatars,
                                          "spectators": spec_names, "server_now": now})
            for s in list(specs.values()):
                self._rt_fire_send(s, {**base, "spectator": True, "avatars": avatars,
                                       "spectators": spec_names, "server_now": now})
            return
        room["_seq"] = room.get("_seq", 0) + 1
        shared = game.snapshot()
        # avatars keyed by uid for the hunter roster + standings.
        uids = [h["uid"] for h in shared["hunters"]] + [s["uid"] for s in shared["scores"]]
        shared.update({
            "stake": room["stake"], "pot": room["pot"], "seq": room["_seq"],
            "server_now": now, "spectators": spec_names,
            "avatars": self._avatars_for(u for u in uids if u),
        })
        for pid, conn in list(room["conns"].items()):
            self._rt_fire_send(conn, {**shared, **game.private_for(pid),
                                      "settle": room["settle_info"].get(pid)})
        for s in list(specs.values()):
            self._rt_fire_send(s, {**shared, "spectator": True, "you": None})

    async def _prophunt_watchdog(self, room: dict) -> None:
        try:
            room["last_tick"] = time.time()
            bcast_accum = 0.0
            interval = 1.0 / self.PH_BROADCAST_HZ
            while True:
                await asyncio.sleep(1.0 / self.PH_SIM_HZ)
                async with self.prophunt_lock:
                    if self.prophunt_room is not room:
                        return
                    game = room.get("game")
                    now = time.time()
                    if game is None:
                        room["last_tick"] = now
                        continue
                    dt = now - room.get("last_tick", now)
                    room["last_tick"] = now
                    game.tick(dt)
                    if game.over:
                        await self._prophunt_settle()
                        await self._prophunt_broadcast()
                        return
                    bcast_accum += dt
                    if bcast_accum >= interval:
                        bcast_accum = 0.0
                        await self._prophunt_broadcast()
        except asyncio.CancelledError:
            pass

    async def _prophunt_forfeit(self, pid: str) -> None:
        room = self.prophunt_room
        seat = next((s for s in room["seats"] if s["pid"] == pid), None)
        if seat is None or seat["uid"] == 0 or seat["uid"] in room["forfeited"]:
            return
        uid = seat["uid"]
        room["forfeited"].add(uid)
        lb = self.lb
        try:
            stats = await lb.server_leaderboard.get_user_stats(uid)
            bal = stats.get("currency", 0)
            await lb._record_audited_transaction(
                user_id=uid, user_identity={"username": seat["name"]},
                game_key="prophunt", amount_delta=-room["stake"],
                balance_before=bal, balance_after=bal, outcome="forfeit",
            )
            await lb.server_leaderboard.record_game_result(uid, "prophunt", False)
        except Exception:
            logger.exception("Prophunt forfeit audit failed (uid=%s)", uid)

    def _prophunt_back_to_lobby(self) -> dict:
        """Reset a finished match to the lobby, keeping connected humans seated
        (unpaid; bots dropped). Buy-ins are collected at the next start."""
        room = self.prophunt_room
        if not room or room["game"] is None:
            return {"ok": False, "error": "No game."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the match first."}
        wd = room.get("watchdog")
        if wd and not wd.done():
            wd.cancel()
        room["watchdog"] = None
        room["seats"] = [{"pid": cpid, "name": conn["name"], "uid": conn["uid"],
                          "is_ai": False, "paid": False}
                         for cpid, conn in room["conns"].items()]
        room["game"] = None
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        room["last_result"] = None
        return {"ok": True}

    async def _prophunt_settle(self) -> None:
        """Pot = the sum of human buy-ins (bots ante nothing). It's split among
        the non-forfeited humans weighted by their score across both rounds, with
        any rounding remainder going to the top scorer (the winner). House-neutral
        PvP — settled raw, no buff multiplier."""
        room = self.prophunt_room
        game = room and room.get("game")
        if not room or room["settled"] or not game or not game.over:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        res = game.result()
        room["last_result"] = res
        winner_uid = res["winner_uid"]
        elig = [s for s in room["seats"] if not s["is_ai"] and s["uid"] not in room["forfeited"]]
        pot = room["pot"]
        escore = {s["uid"]: max(0, int(res["scores"].get(s["uid"], 0))) for s in elig}
        total = sum(escore.values())
        shares: dict[int, int] = {}
        if elig:
            if total > 0:
                for uid, sc in escore.items():
                    shares[uid] = pot * sc // total
                left = pot - sum(shares.values())
                if left:
                    top = max(escore, key=lambda u: (escore[u], u == winner_uid))
                    shares[top] = shares.get(top, 0) + left
            else:
                shares = self._split_even(pot, [s["uid"] for s in elig])
        for s in elig:
            uid = s["uid"]
            share = int(shares.get(uid, 0))
            net = share - room["stake"]
            won = uid == winner_uid
            try:
                if share > 0:
                    credit = await lb.server_leaderboard.modify_currency(uid, share)
                    bal_before, bal_after = credit["previous_balance"], credit["new_balance"]
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal_before = bal_after = stats.get("currency", 0)
                outcome = "win" if won else ("push" if net == 0 else "loss")
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity={"username": s["name"]},
                    game_key="prophunt", amount_delta=net,
                    balance_before=bal_before, balance_after=bal_after, outcome=outcome,
                )
                room["settle_info"][s["pid"]] = {"net": net, "outcome": outcome,
                                                 "audit_id": audit.get("audit_id")}
                await lb.server_leaderboard.record_game_result(uid, "prophunt", won)
            except Exception:
                logger.exception("Prophunt settle failed (uid=%s)", uid)

    def _prophunt_add_bot(self, room: dict) -> None:
        self._prophunt_seat_seq += 1
        n = sum(1 for s in room["seats"] if s["is_ai"]) + 1
        room["seats"].append({"pid": f"ph{self._prophunt_seat_seq}",
                              "name": f"🤖 Bot {n}", "uid": 0, "is_ai": True})

    async def handle_prophunt_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            if first.get("spectate"):
                sid = None
                try:
                    async with self.prophunt_lock:
                        room = self.prophunt_room
                        if room is None:
                            await ws.send_json({"type": "error", "error": "No Hide & Hunt match to watch right now."})
                            await ws.close()
                            return ws
                        self._prophunt_seat_seq += 1
                        sid = f"phspec{self._prophunt_seat_seq}"
                        room.setdefault("spectators", {})[sid] = {"ws": ws, "name": name}
                        await self._prophunt_broadcast()
                    await self._spectator_wait(ws)
                finally:
                    if sid is not None:
                        async with self.prophunt_lock:
                            room = self.prophunt_room
                            if room is not None:
                                (room.get("spectators") or {}).pop(sid, None)
                                await self._prophunt_broadcast()
                return ws

            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.prophunt_lock:
                room = self.prophunt_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # again / being locked out by the match-underway guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._prophunt_broadcast()
                else:
                    if room is not None and room["game"] is not None:
                        await ws.send_json({"type": "error",
                                            "error": "A match is already underway — spectate or wait for the next round."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    total = len(room["seats"]) if room else 0
                    if total >= self.PH_MAX_SEATS:
                        await ws.send_json({"type": "error", "error": f"Lobby is full ({self.PH_MAX_SEATS} players)."})
                        await ws.close()
                        return ws
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the buy-in."})
                        await ws.close()
                        return ws
                    self._prophunt_seat_seq += 1
                    pid = f"ph{self._prophunt_seat_seq}"
                    if room is None:
                        room = {"game": None, "stake": stake, "pot": 0, "conns": {},
                                "seats": [], "settled": False, "settle_info": {},
                                "forfeited": set(), "last_result": None, "spectators": {},
                                "watchdog": None, "last_tick": 0.0}
                        self.prophunt_room = room
                    room["seats"].append({"pid": pid, "name": name, "uid": uid, "is_ai": False, "paid": True})
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    await self._prophunt_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                # Hot path: movement intents apply silently (loop owns broadcasts).
                if mtype == "input":
                    async with self.prophunt_lock:
                        room = self.prophunt_room
                        game = room and room.get("game")
                        if game is not None:
                            mv = data.get("move") or [0, 0]
                            game.set_intent(
                                pid,
                                move=(mv[0] if len(mv) > 0 else 0, mv[1] if len(mv) > 1 else 0),
                            )
                    continue
                async with self.prophunt_lock:
                    room = self.prophunt_room
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if game is None:
                        if mtype == "addbot":
                            if len(room["seats"]) < self.PH_MAX_SEATS:
                                self._prophunt_add_bot(room)
                            else:
                                res = {"ok": False, "error": f"Lobby is full ({self.PH_MAX_SEATS})."}
                        elif mtype == "removebot":
                            bots = [s for s in room["seats"] if s["is_ai"]]
                            if bots:
                                room["seats"].remove(bots[-1])
                        elif mtype == "fillbots":
                            try:
                                target = int(data.get("count", self.PH_MAX_SEATS))
                            except (TypeError, ValueError):
                                target = self.PH_MAX_SEATS
                            target = max(len(room["seats"]), min(self.PH_MAX_SEATS, target))
                            while len(room["seats"]) < target:
                                self._prophunt_add_bot(room)
                        elif mtype == "back_to_lobby":
                            res = self._prophunt_back_to_lobby()
                        elif mtype == "start":
                            if not 2 <= len(room["seats"]) <= self.PH_MAX_SEATS:
                                res = {"ok": False, "error": "Need 2-12 players to start."}
                            else:
                                res = await self._mp_charge_unpaid(room["seats"], room["stake"])
                            if res.get("ok"):
                                humans = sum(1 for s in room["seats"] if not s["is_ai"])
                                room["game"] = PropHuntGame([
                                    {"pid": s["pid"], "name": s["name"],
                                     "uid": s["uid"], "is_ai": s["is_ai"]}
                                    for s in room["seats"]
                                ])
                                room["pot"] = room["stake"] * humans
                                room["last_tick"] = time.time()
                                if not room.get("watchdog"):
                                    room["watchdog"] = asyncio.create_task(self._prophunt_watchdog(room))
                        elif mtype == "leave":
                            break
                    else:
                        if mtype == "disguise":
                            res = game.disguise(pid, str(data.get("kind", "")))
                        elif mtype == "shoot":
                            res = game.shoot_object(pid, str(data.get("object_id", "")))
                        elif mtype == "leave":
                            break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid")})
                        except Exception:
                            pass
                    await self._prophunt_broadcast()
        except Exception:
            logger.exception("Prophunt WS error")
        finally:
            if pid is not None:
                async with self.prophunt_lock:
                    room = self.prophunt_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        if room["game"] is None and not room["settled"]:
                            # Refund only a seat that actually paid (after a
                            # return-to-lobby reset seats are unpaid).
                            seat = next((s for s in room["seats"] if s["pid"] == pid), None)
                            if seat is not None:
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Prophunt lobby refund failed")
                                room["seats"].remove(seat)
                        elif room["game"] is not None and not room["settled"]:
                            await self._prophunt_forfeit(pid)
                            # Mirror royale: a forfeit that ends the match must
                            # settle before teardown, else survivors go unpaid.
                            await self._prophunt_settle()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._prophunt_broadcast()
                        else:
                            for s in list((room.get("spectators") or {}).values()):
                                try:
                                    await s["ws"].close()
                                except Exception:
                                    pass
                            self.prophunt_room = None
        return ws

    # ── Live Derby (pari-mutuel betting on one shared horse race) ───────
    async def _derby_broadcast(self) -> None:
        room = self.derby_room
        if not room:
            return
        pools: dict[int, int] = {}
        for b in room["bets"].values():
            pools[b["horse"]] = pools.get(b["horse"], 0) + b["amount"]
        base = {
            "phase": room["phase"],  # betting | results
            "horses": horserace_game.HORSES,
            "pools": pools,
            "total_pool": sum(pools.values()),
            "bettors": [{"pid": p, "name": b["name"], "horse": b["horse"], "amount": b["amount"]}
                        for p, b in room["bets"].items()],
            "can_race": len(room["bets"]) >= 2,
            "race_no": room["race_no"],
            "last_race": room["last_race"],
            "watchers": len(room["conns"]),
        }
        for pid, conn in list(room["conns"].items()):
            try:
                st = dict(base)
                st["you"] = pid
                st["your_bet"] = room["bets"].get(pid)
                st["your_settle"] = (room["last_race"] or {}).get("settles", {}).get(pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    async def _derby_run(self) -> None:
        """Run the race and settle the pari-mutuel pool (derby_lock held).
        Winners split the whole pool pro-rata to their stake (PvP pool —
        settled raw); leftover integer Bucks go to the largest winning stake.
        Nobody picked the winner -> everyone is refunded."""
        room = self.derby_room
        lb = self.lb
        bets = room["bets"]
        if len(bets) < 2 or lb is None:
            return
        outcome = horserace_game.run_race()
        pool = sum(b["amount"] for b in bets.values())
        winners = {p: b for p, b in bets.items() if b["horse"] == outcome["winner_id"]}
        payouts: dict[str, int] = {}
        if winners:
            wtotal = sum(b["amount"] for b in winners.values())
            paid = 0
            for p, b in winners.items():
                payouts[p] = pool * b["amount"] // wtotal
                paid += payouts[p]
            biggest = max(winners, key=lambda p: winners[p]["amount"])
            payouts[biggest] += pool - paid
        else:
            payouts = {p: b["amount"] for p, b in bets.items()}  # refund
        settles: dict[str, dict] = {}
        for p, b in bets.items():
            pay = payouts.get(p, 0)
            net = pay - b["amount"]
            try:
                if pay > 0:
                    credit = await lb.server_leaderboard.modify_currency(b["uid"], pay)
                    bal_before, bal_after = credit["previous_balance"], credit["new_balance"]
                else:
                    stats = await lb.server_leaderboard.get_user_stats(b["uid"])
                    bal_before = bal_after = stats.get("currency", 0)
                outcome_str = "win" if net > 0 else ("push" if net == 0 else "loss")
                audit = await lb._record_audited_transaction(
                    user_id=b["uid"], user_identity={"username": b["name"]},
                    game_key="horselive", amount_delta=net,
                    balance_before=bal_before, balance_after=bal_after, outcome=outcome_str,
                )
                await lb.server_leaderboard.record_game_result(b["uid"], "horselive", net > 0)
                settles[p] = {"net": net, "payout": pay, "outcome": outcome_str,
                              "audit_id": audit.get("audit_id")}
            except Exception:
                logger.exception("Derby settle failed (uid=%s)", b.get("uid"))
        room["race_no"] += 1
        room["last_race"] = {
            "winner_id": outcome["winner_id"], "winner_name": outcome["winner_name"],
            "finish_order": outcome["finish_order"],
            "results": [{"name": b["name"], "horse": b["horse"], "amount": b["amount"],
                         "payout": payouts.get(p, 0), "net": payouts.get(p, 0) - b["amount"]}
                        for p, b in bets.items()],
            "refunded": not winners,
            "settles": settles,
        }
        room["bets"] = {}
        room["phase"] = "results"

    # ── Casino Experience (beta): walkable 3D casino floor ───────────────────
    # A pure presence / position-sync hub. Clients report their own pose at
    # ~12 Hz; the server stores the latest and fans a snapshot of everyone out
    # at FLOOR_BROADCAST_HZ. Nothing is at stake on the floor (money only moves
    # inside the games a player launches from a station), so the room carries no
    # economy state and the client-reported position is trusted.
    FLOOR_BROADCAST_HZ = 12
    FLOOR_HALF = 260.0  # clamp bound covering the casino building AND the
    # walkable Las Vegas Blvd strip. The casino footprint is small (X[-44,44]
    # Z[-36,56]) but the strip props/sidewalks extend to ~±184 (The Nugget,
    # Apex Karting, dive bar, corner bank). A tight bound here silently squashed
    # everyone on the strip back onto the casino frontage in the shared snapshot
    # (e.g. a player in the strip club appeared on the sidewalk out front). This
    # is only a NaN/garbage sanity guard, so keep it comfortably >= the largest
    # real extent.

    @staticmethod
    def _floor_num(v, lo: float, hi: float, default: float = 0.0) -> float:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return default
        if f != f or f in (float("inf"), float("-inf")):  # NaN / inf guard
            return default
        return max(lo, min(hi, f))

    _FLOOR_LOOK_KEYS = ("skin", "hair", "shirt", "pants", "hat")
    # Body fields relayed so remote players render with their real gender + anatomy
    # (drives the nude body + bulge/breast shaping in the strip club / acts). All
    # sliders are 0..1 (default 0.5); gender gates the gendered nude treatment.
    _FLOOR_ANATOMY_KEYS = ("penisLen", "penisGirth", "ballsSize", "breastSize", "tightness")

    def _floor_clean_look(self, look) -> dict:
        """Coerce an avatar-look payload to {skin, hair, shirt, pants, hat} small
        ints plus the body fields (gender + anatomy sliders). The floor relays
        cosmetics AND body shape so others see you as you actually look; unknown/
        garbage fields are dropped and every slot is clamped."""
        look = look if isinstance(look, dict) else {}
        out = {}
        for key in self._FLOOR_LOOK_KEYS:
            try:
                out[key] = max(0, min(31, int(look.get(key, 0))))
            except (TypeError, ValueError):
                out[key] = 0
        out["gender"] = "female" if look.get("gender") == "female" else "male"
        for key in self._FLOOR_ANATOMY_KEYS:
            out[key] = self._floor_num(look.get(key, 0.5), 0.0, 1.0, 0.5)
        return out

    _DANCE_IDS = frozenset({"two_step", "hands_up", "robot", "gas_spin", "vogue", "shuffle"})
    # Building alarm zones a client may report pulling (mirrored to everyone so the
    # right building's strobes/horn light up on their screens).
    _ALARM_ZONE_IDS = frozenset({"casino", "dive", "sapphire", "nugget", "apex", "bank"})

    # ── Traffic-signal phase machine (server-authoritative) ──────────────────
    # A 1:1 port of CasinoScene.PHASES in scene.ts (~line 1241). ONLY (t, ped)
    # matter server-side (lamp colours are client-only) — `ped` names which
    # pedestrian crossing may WALK in that phase ("blvd"/"cross"/None). KEEP THIS
    # IN SYNC WITH scene.ts PHASES — both must change together or the lights and
    # the roamer crossings desync.
    _SIGNAL_PHASES: tuple[tuple[float, str | None], ...] = (
        (6.0, None),     # lead protected EB-left
        (3.0, None),     # protected clearing
        (14.0, "cross"), # thru both ways; parallel (cross-street) crosswalk walks
        (3.0, None),     # boulevard clearance
        (1.5, None),     # all-red
        (12.0, "blvd"),  # side-street turns; boulevard crosswalks walk
        (3.0, None),     # side-street clearance
        (1.5, None),     # all-red
    )
    _SIGNAL_FLASH_SECS = 6.0  # solid WALK ends, flashing DON'T-WALK clearance begins

    def _signal_t(self) -> float:
        """Current position in the signal cycle (seconds, monotonic)."""
        total = sum(p[0] for p in self._SIGNAL_PHASES)
        return (time.monotonic() - self._signal_epoch) % total

    def _ped_walking(self, crossing: str, t: float | None = None) -> tuple[bool, float]:
        """Is the WALK man lit for ``crossing`` ("blvd"/"cross") right now? Returns
        (active, remain) where active = solid-or-flashing walk for that crossing and
        remain = seconds left in the active phase. A roamer should step off only when
        ``active and remain > guard`` so she clears before the don't-walk flash."""
        if t is None:
            t = self._signal_t()
        acc = 0.0
        for dur, ped in self._SIGNAL_PHASES:
            acc += dur
            if t < acc:
                return (ped == crossing), (acc - t)
        return False, 0.0

    # ── Shared strip-club stripper roster ────────────────────────────────────
    # The Sapphire strippers are SERVER-OWNED so every client renders the same
    # girls in the same spots and two players can't engage the same one. The
    # server runs NO wander AI — each stripper idles at her home until a player
    # claims her (strip_engage), then the performer's pose carries the act and
    # everyone renders a partner avatar paired to that player. Looks use only the
    # five _FLOOR_LOOK_KEYS (skin/hair/shirt/pants/hat); nudity is an act flag.
    # `kind`: "pole"/"stage" = stage dancers (always animate, never engageable);
    # "floor" = engageable strippers a player can proposition. Home spots mirror
    # the former client spawns (spawnStripperDancers + the roaming kind:"stripper"
    # NPCs) so the club looks unchanged.
    _STRIPPER_SEED: tuple[dict, ...] = (
        # Stage dancers (decorative, always dancing).
        {"id": "sd0", "name": "Crystal", "look": {"skin": 0, "hair": 7, "pants": 1}, "x": 27.0, "z": -133.0, "ry": 0.0, "kind": "pole", "male": False},
        {"id": "sd1", "name": "Diamond", "look": {"skin": 4, "hair": 4, "pants": 1}, "x": 27.0, "z": -120.0, "ry": 3.1416, "kind": "stage", "male": False},
        {"id": "sd2", "name": "Jade", "look": {"skin": 2, "hair": 5, "pants": 1}, "x": 18.0, "z": -124.0, "ry": 1.5708, "kind": "stage", "male": False},
        {"id": "sd3", "name": "Ruby", "look": {"skin": 6, "hair": 1, "pants": 1}, "x": 36.0, "z": -124.0, "ry": -1.5708, "kind": "stage", "male": False},
        {"id": "sd4", "name": "Amber", "look": {"skin": 1, "hair": 3, "pants": 1}, "x": 22.0, "z": -112.0, "ry": 3.1416, "kind": "stage", "male": False},
        # Engageable strippers (proposition flow). 3 female + 1 nude male stripper.
        {"id": "rs0", "name": "Roxy", "look": {"skin": 0, "hair": 7, "pants": 1}, "x": 20.0, "z": -110.0, "ry": 3.1416, "kind": "floor", "male": False},
        {"id": "rs1", "name": "Candy", "look": {"skin": 5, "hair": 4, "pants": 1}, "x": 30.0, "z": -110.0, "ry": 3.1416, "kind": "floor", "male": False},
        {"id": "rs2", "name": "Bambi", "look": {"skin": 2, "hair": 8, "pants": 1}, "x": 24.0, "z": -108.0, "ry": 3.1416, "kind": "floor", "male": False},
        {"id": "rsm", "name": "Maximo", "look": {"skin": 4, "hair": 3}, "x": 33.0, "z": -108.0, "ry": 3.1416, "kind": "floor", "male": True},
    )

    # ── Roaming strippers (server-authoritative position) ────────────────────
    # A derivative of the Sapphire girls that roams OUTSIDE the strip club, visible
    # to everyone in the SAME spot (the server drives wander + crossing and broadcasts
    # live x/z/ry/anim). `kind:"roam"` is the discriminator the client uses to render
    # them from the snapshot (never as a local NPC). One per casino floor confined to
    # an open `area` AABB; the street ones (PR4) carry a `route` waypoint loop instead.
    # They are topless + lap-dance-only off floor 2; on floor 2 (Penthouse) they do the
    # full act on the VIP couch. AABBs are hand-picked OPEN boxes (the server has no
    # collider model) — keep them inset from walls / clear of stations.
    _ROAMER_SEED: tuple[dict, ...] = (
        # One per main-casino floor (floor 0..3), confined to that floor.
        {"id": "rm0", "name": "Lexi", "look": {"skin": 3, "hair": 2, "pants": 1, "gender": "female"}, "kind": "roam", "male": False,
         "floor": 0, "x": 0.0, "z": -29.0, "ry": 0.0, "speed": 2.4, "area": {"minX": -22.0, "maxX": 22.0, "minZ": -34.0, "maxZ": -24.0}},
        {"id": "rm1", "name": "Nova", "look": {"skin": 5, "hair": 6, "pants": 1, "gender": "female"}, "kind": "roam", "male": False,
         "floor": 1, "x": 0.0, "z": -29.0, "ry": 0.0, "speed": 2.4, "area": {"minX": -22.0, "maxX": 22.0, "minZ": -34.0, "maxZ": -24.0}},
        {"id": "rm2", "name": "Sasha", "look": {"skin": 1, "hair": 4, "pants": 1, "gender": "female"}, "kind": "roam", "male": False,
         "floor": 2, "x": 0.0, "z": -29.0, "ry": 0.0, "speed": 2.3, "area": {"minX": -24.0, "maxX": 24.0, "minZ": -35.0, "maxZ": -23.0}},
        {"id": "rm3", "name": "Vixen", "look": {"skin": 6, "hair": 8, "pants": 1, "gender": "female"}, "kind": "roam", "male": False,
         "floor": 3, "x": 0.0, "z": 0.0, "ry": 0.0, "speed": 2.5, "area": {"minX": -18.0, "maxX": 18.0, "minZ": -16.0, "maxZ": 16.0}},
        # Sidewalk roamers (floor 0) — patrol the strip on a waypoint loop, crossing the
        # boulevard at x=11 and the cross street at z=-89. Dwell nodes stay clear of
        # building doors (dive x=-27, sapphire x=27 @ z=-99) and the plaza gate (x[-6,6]).
        #
        # They used to carry `wait` nodes at the curbs and hold there until the WALK man
        # was lit. Those are GONE, because the world style is a client-only setting and
        # the server cannot know (or vary by) which style a given viewer is in: in anime
        # the boulevard is a car-free pedestrian mall with no signals at all, so a roamer
        # standing at an invisible curb waiting on a light nobody can see reads as a
        # frozen NPC. Waiting bought realism in one style and a bug in the other, for a
        # crossing that is safe in both — nothing has driven on this road since the cars
        # became style-gated. `_ped_walking` and `_ROAMER_CROSS_GUARD` stay: the signal
        # phase machine still runs for the vegas lamps, it just no longer gates walking.
        {"id": "swk0", "name": "Aria", "look": {"skin": 4, "hair": 1, "pants": 1, "gender": "female"}, "kind": "roam", "male": False,
         "floor": 0, "x": 16.0, "z": -92.0, "ry": 0.0, "speed": 2.4, "route": (
             {"x": 16.0, "z": -92.0}, {"x": 11.0, "z": -87.0}, {"x": 11.0, "z": -69.0},
             {"x": 16.0, "z": -64.0}, {"x": 6.0, "z": -64.0}, {"x": 11.0, "z": -69.0}, {"x": 11.0, "z": -87.0},
         )},
        {"id": "swk1", "name": "Mia", "look": {"skin": 2, "hair": 5, "pants": 1, "gender": "female"}, "kind": "roam", "male": False,
         "floor": 0, "x": -20.0, "z": -91.0, "ry": 0.0, "speed": 2.4, "route": (
             {"x": -20.0, "z": -91.0}, {"x": -9.0, "z": -89.0}, {"x": 9.0, "z": -89.0},
             {"x": 20.0, "z": -91.0}, {"x": 9.0, "z": -89.0}, {"x": -9.0, "z": -89.0},
         )},
    )
    _ROAMER_DWELL = (5.0, 11.0)  # seconds between picking new wander targets (min, max)
    _ROAMER_CROSS_GUARD = 8.0    # only step off the curb if this many WALK seconds remain
    # (the ~18u crossing takes ~7.5s at speed 2.4 — she must clear before the don't-walk flash)

    # Act kinds / positions a performer's pose may carry (mirrored onto the
    # engaged stripper so observers can render the partner avatar).
    _ACT_KINDS = frozenset({"lap", "hookup", "bj", "male_sex", "spill", "nude"})
    _ACT_POS = frozenset({"ride", "reverse", "doggy", "seated", "behind", "knees"})
    _STRIP_ACT_STALE = 20.0  # auto-release a stripper engaged with no fresh act for this long

    def _seed_strippers(self) -> dict:
        """Build a fresh roster keyed by sid for a new floor room. All strippers
        start idle at home; engagement state lives only in memory for this room."""
        roster: dict[str, dict] = {}
        for s in self._STRIPPER_SEED:
            # Derive gender from the male flag so partner avatars render with the right
            # body (else _floor_clean_look defaults gender to male and the girls would
            # render with male anatomy when nude). Anatomy sliders default to 0.5.
            look = dict(s["look"]); look.setdefault("gender", "male" if s["male"] else "female")
            roster[s["id"]] = {
                "id": s["id"], "name": s["name"], "look": self._floor_clean_look(look),
                "home": {"x": s["x"], "z": s["z"], "ry": s["ry"]},
                # Live position == home for the (static) Sapphire strippers.
                "x": s["x"], "z": s["z"], "ry": s["ry"], "floor": 0, "anim": "idle",
                "kind": s["kind"], "male": s["male"],
                "state": "idle", "by": None, "act": None, "last_act_ts": 0.0,
            }
        # Server-driven roamers (live wander position).
        for s in self._ROAMER_SEED:
            roster[s["id"]] = {
                "id": s["id"], "name": s["name"], "look": self._floor_clean_look(s["look"]),
                "home": {"x": s["x"], "z": s["z"], "ry": s["ry"]},
                "x": s["x"], "z": s["z"], "ry": s["ry"], "floor": s["floor"], "anim": "idle",
                "kind": "roam", "male": s["male"], "speed": s["speed"],
                "area": s.get("area"), "route": s.get("route"), "node": 0,
                "target": None, "repath": 0.0, "wait_for": None,
                "state": "idle", "by": None, "act": None, "last_act_ts": 0.0,
            }
        return roster

    def _floor_release_by(self, room: dict, pid) -> bool:
        """Free every roster slot engaged by ``pid`` (idle reset). Returns True if
        anything changed. Caller must hold floor_lock."""
        changed = False
        for s in (room.get("strippers") or {}).values():
            if s["by"] == pid:
                s["state"] = "idle"; s["by"] = None; s["act"] = None
                changed = True
        return changed

    def _floor_clean_act(self, act) -> dict | None:
        """Validate a strip-act block from a pose. Returns a slim dict or None.
        Drops the act entirely if the sid or kind is missing/invalid (so a garbage
        payload never animates a stripper). Ownership (does this client own that
        stripper?) is enforced separately in the pose handler, which has the roster."""
        if not isinstance(act, dict):
            return None
        sid = act.get("sid")
        kind = act.get("kind")
        if not sid or kind not in self._ACT_KINDS:
            return None
        room = act.get("room")
        pos = act.get("pos")
        return {
            "sid": str(sid)[:8],
            "kind": kind,
            "room": room if room in (0, 1) else None,
            "pos": pos if pos in self._ACT_POS else None,
            "nude": bool(act.get("nude")),
            "phase": self._floor_num(act.get("phase"), 0.0, 1.0, 0.0),
        }

    def _floor_apply_pose(self, conn: dict, data: dict) -> None:
        h = self.FLOOR_HALF
        st = data.get("station")
        dance = data.get("dance")
        alarm = data.get("alarm")
        sroom = data.get("striproom")
        conn["pose"] = {
            "x": self._floor_num(data.get("x"), -h, h),
            "z": self._floor_num(data.get("z"), -h, h),
            "ry": self._floor_num(data.get("ry"), -7.0, 7.0),
            "floor": int(self._floor_num(data.get("floor"), 0, 8, 0)),
            "y": self._floor_num(data.get("y"), -2.0, 40.0),
            "anim": "walk" if data.get("anim") == "walk" else "idle",
            "vice": data.get("vice") if data.get("vice") in ("drink", "drug") else None,
            "emote": data.get("emote") if data.get("emote") in ("wave", "dance", "clap", "cheer", "bow") else None,
            "station": str(st)[:32] if st else None,
            "dance": str(dance)[:16] if dance in self._DANCE_IDS else None,
            "alarm": alarm if alarm in self._ALARM_ZONE_IDS else None,
            "act": self._floor_clean_act(data.get("act")),
            "striproom": sroom if sroom in (0, 1) else None,
            # Live body state so others see you nude + hard in real time (strip club / acts).
            "nude": bool(data.get("nude")),
            "arousal": self._floor_num(data.get("arousal"), 0.0, 1.0, 0.0),
            # Riding a go-kart at Apex — remotes render a kart under the avatar.
            # kart_idx is the pit slot they took, so remotes can paint the kart
            # its real colour and hide the copy still parked in the pit lane.
            "kart": bool(data.get("kart")),
            "kart_idx": int(self._floor_num(data.get("kart_idx"), 0, 3, 0)),
        }

    def _floor_snapshot(self, you_pid) -> dict:
        room = self.floor_room
        players = []
        for pid, conn in room["conns"].items():
            pose = conn.get("pose") or {}
            players.append({
                "pid": pid, "uid": conn["uid"], "name": conn["name"],
                "x": pose.get("x", 0.0), "z": pose.get("z", 0.0),
                "ry": pose.get("ry", 0.0),
                "floor": pose.get("floor", 0), "y": pose.get("y", 0.0),
                "anim": pose.get("anim", "idle"), "vice": pose.get("vice"),
                "emote": pose.get("emote"),
                "station": pose.get("station"), "look": conn.get("look", {}),
                "dance": pose.get("dance"), "alarm": pose.get("alarm"),
                "act": pose.get("act"), "striproom": pose.get("striproom"),
                "nude": pose.get("nude", False), "arousal": pose.get("arousal", 0.0),
                # Apex go-kart ride state. Relaying this is what puts a kart under
                # a remote driver — without it everyone else just sees them
                # sprinting round the circuit on foot.
                "kart": pose.get("kart", False), "kart_idx": pose.get("kart_idx", 0),
            })
        # Shared stripper roster — slim records every frame. Static Sapphire girls
        # report home x/z; roamers report their live server-driven position + anim/floor.
        strippers = []
        for s in (room.get("strippers") or {}).values():
            strippers.append({
                "sid": s["id"], "name": s["name"], "look": s["look"],
                "x": round(s["x"], 2), "z": round(s["z"], 2), "ry": round(s["ry"], 3),
                "floor": s.get("floor", 0), "anim": s.get("anim", "idle"),
                "kind": s["kind"], "male": s["male"],
                "state": s["state"], "by": s["by"], "act": s["act"],
            })
        snap = {"type": "snapshot", "you": you_pid, "players": players, "strippers": strippers,
                "traffic_t": round(self._signal_t(), 2)}
        race = self._floor_race_view(room)
        if race:
            snap["race"] = race
        # Shared blackjack tables — same public view for everyone (the dealer's
        # hole card is masked inside _floor_table_view). Empty tables are omitted.
        tables = {tid: self._floor_table_view(t)
                  for tid, t in (room.get("tables") or {}).items() if t["seats"]}
        if tables:
            snap["tables"] = tables
        return snap

    # ── Apex kart races: tiny state machine riding the floor room. Laps are
    # client-reported (no economy at stake — bragging rights), the server owns
    # join window / countdown / standings / finish order. ──────────────────────
    _RACE_LAPS = 3  # default; the race CREATOR may pick 1-10 via race_join
    # House-funded podium prizes, MULTIPLAYER ONLY (>=2 on the grid at GO) and
    # scaled by grid size: prize = base * n_start. 2nd needs a 3+ field, 3rd 4+.
    _RACE_PRIZE_BASE = {1: 750, 2: 350, 3: 200}
    _RACE_JOIN_WINDOW = 15.0
    _RACE_MAX = 6
    _RACE_RESULTS_SECS = 12.0
    _RACE_FINISH_GRACE = 60.0  # everyone else gets this long once someone finishes

    def _floor_race_view(self, room: dict) -> dict | None:
        race = room.get("race")
        if not race:
            return None
        now = time.time()
        recs = sorted(
            race["entrants"].items(),
            key=lambda kv: (kv[1]["finished_at"] is None,
                            kv[1]["finished_at"] or 0.0,
                            -kv[1]["laps"], kv[1]["slot"]),
        )
        entrants = [{
            "pid": pid, "name": e["name"], "slot": e["slot"], "laps": e["laps"],
            "last_ms": e["last_ms"],
            "place": place if e["finished_at"] is not None else None,
            "prize": e.get("prize"),
        } for place, (pid, e) in enumerate(recs, start=1)]
        return {
            "state": race["state"], "laps": race.get("laps", self._RACE_LAPS),
            "start_in": round(max(0.0, race["start_at"] - now), 2) if race["state"] == "counting" else 0.0,
            "entrants": entrants,
            "sectors": list(race.get("best_sectors") or [None] * 4),
            "sector_pids": list(race.get("sector_pid") or [None] * 4),
        }

    def _floor_race_step(self, room: dict) -> list[dict]:
        """Advance countdown/finish/results timers (caller holds floor_lock).
        Returns podium payout jobs when a MULTIPLAYER race just finished."""
        race = room.get("race")
        if not race:
            return []
        now = time.time()
        if race["state"] == "counting" and now >= race["start_at"]:
            if race["entrants"]:
                race["state"] = "running"
                race["n_start"] = len(race["entrants"])  # grid size fixes the prize scale
            else:
                room["race"] = None
        elif race["state"] == "running":
            ents = list(race["entrants"].values())
            fins = [e["finished_at"] for e in ents if e["finished_at"] is not None]
            if not ents or len(fins) == len(ents) or (fins and now - min(fins) > self._RACE_FINISH_GRACE):
                race["state"] = "results"
                race["results_until"] = now + self._RACE_RESULTS_SECS
                return self._floor_race_prizes(race)
        elif race["state"] == "results" and now >= race.get("results_until", 0.0):
            room["race"] = None
        return []

    def _floor_race_prizes(self, race: dict) -> list[dict]:
        """Podium payout jobs for a just-finished race. MULTIPLAYER ONLY: solo
        practice runs pay nothing; prizes scale with the grid size at GO
        (2nd place needs a 3+ field, 3rd a 4+ field). Caller holds floor_lock."""
        n = race.get("n_start", 0)
        if n < 2:
            return []
        finishers = sorted(
            ((pid, e) for pid, e in race["entrants"].items() if e["finished_at"] is not None),
            key=lambda kv: kv[1]["finished_at"],
        )
        jobs: list[dict] = []
        for place, (pid, e) in enumerate(finishers, start=1):
            base = self._RACE_PRIZE_BASE.get(place)
            if base is None or (place == 2 and n < 3) or (place == 3 and n < 4):
                continue
            prize = base * n
            e["prize"] = prize  # nominal now; the settle task writes the buffed net back
            jobs.append({"pid": pid, "uid": e["uid"], "name": e["name"], "prize": prize, "place": place})
        return jobs

    async def _floor_race_settle(self, jobs: list[dict]) -> None:
        """Credit podium prizes via _settle_simple (drivingsim game key — house
        pays, audit + buff parity). Own task so a loop cancel can't strand money."""
        for job in jobs:
            result = {"net": job["prize"], "outcome": f"race_p{job['place']}"}
            try:
                async with self._txn_lock:
                    await self._settle_simple(
                        job["uid"], {"username": job["name"] or f"user{job['uid']}"},
                        "drivingsim", job["prize"], 0,
                        result=result, profit_only=True,
                    )
            except Exception:
                logger.exception("Kart race prize settle failed")
                continue
            # Show the EFFECTIVE prize (buffs may scale it) on the results board.
            async with self.floor_lock:
                room = self.floor_room
                race = room.get("race") if room else None
                e = race["entrants"].get(job["pid"]) if race else None
                if e is not None and e.get("uid") == job["uid"]:
                    e["prize"] = result["net"]

    async def _floor_race_join(self, pid, laps=None) -> None:
        async with self.floor_lock:
            room = self.floor_room
            conn = room and room["conns"].get(pid)
            if conn is None:
                return
            race = room.get("race")
            if race is None:
                # The creator configures the lap count (joiners' values are ignored).
                try:
                    n_laps = max(1, min(10, int(laps)))
                except (TypeError, ValueError):
                    n_laps = self._RACE_LAPS
                # best_sectors: quickest split ANYONE in this race has done for
                # each of the 4 sectors, and who holds it — the client lights a
                # bar gold when the holder is you.
                race = {"state": "counting", "start_at": time.time() + self._RACE_JOIN_WINDOW,
                        "entrants": {}, "laps": n_laps,
                        "best_sectors": [None] * 4, "sector_pid": [None] * 4}
                room["race"] = race
            if race["state"] != "counting" or pid in race["entrants"] or len(race["entrants"]) >= self._RACE_MAX:
                return
            used = {e["slot"] for e in race["entrants"].values()}
            slot = next(i for i in range(self._RACE_MAX) if i not in used)
            race["entrants"][pid] = {"name": conn["name"], "uid": conn["uid"], "slot": slot,
                                     "laps": 0, "last_ms": None, "finished_at": None, "prize": None}

    def _floor_race_drop(self, room: dict, pid) -> None:
        """Remove an entrant (leave/disconnect). Caller holds floor_lock."""
        race = room.get("race")
        if not race:
            return
        race["entrants"].pop(pid, None)
        if not race["entrants"] and race["state"] != "results":
            room["race"] = None

    async def _floor_race_lap(self, pid, ms) -> None:
        try:
            ms_f = float(ms)
        except (TypeError, ValueError):
            return
        async with self.floor_lock:
            room = self.floor_room
            race = room and room.get("race")
            if not race or race["state"] != "running":
                return
            e = race["entrants"].get(pid)
            if e is None or e["finished_at"] is not None:
                return
            e["laps"] += 1
            e["last_ms"] = max(0.0, min(ms_f, 600000.0))
            if e["laps"] >= race.get("laps", self._RACE_LAPS):
                e["finished_at"] = time.time()

    async def _floor_race_sector(self, pid, idx, ms) -> None:
        """Client finished sector `idx` in `ms`. Keep the quickest per sector
        across the whole grid, so each racer can see whether they hold it."""
        try:
            i = int(idx)
            ms_f = float(ms)
        except (TypeError, ValueError):
            return
        if not (0 <= i < 4) or not (0.0 < ms_f < 600000.0):
            return
        async with self.floor_lock:
            room = self.floor_room
            race = room and room.get("race")
            if not race or race["state"] != "running":
                return
            if pid not in race["entrants"]:
                return
            best = race.setdefault("best_sectors", [None] * 4)
            holder = race.setdefault("sector_pid", [None] * 4)
            if best[i] is None or ms_f < best[i]:
                best[i] = ms_f
                holder[i] = pid

    async def _floor_broadcast(self) -> None:
        room = self.floor_room
        if room is None:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                await conn["ws"].send_json(self._floor_snapshot(pid))
            except Exception:
                pass

    async def _floor_loop(self, room: dict) -> None:
        """Per-room broadcast pump — runs while anyone is on the floor."""
        period = 1.0 / self.FLOOR_BROADCAST_HZ
        try:
            while True:
                await asyncio.sleep(period)
                async with self.floor_lock:
                    if self.floor_room is not room or not room["conns"]:
                        break
                    self._floor_release_stale(room)
                    self._floor_step_roamers(room, period)
                    race_jobs = self._floor_race_step(room)
                    settle_jobs = self._floor_tables_step(room)
                    await self._floor_broadcast()
                if settle_jobs:
                    # Own task: a loop cancel (room teardown) can't strand payouts.
                    asyncio.create_task(self._floor_tables_settle(settle_jobs))
                if race_jobs:
                    asyncio.create_task(self._floor_race_settle(race_jobs))
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Casino floor loop error")

    def _floor_release_stale(self, room: dict) -> None:
        """Auto-release any stripper whose performer stopped sending act updates
        (walked off / tabbed out without a clean strip_release). Caller holds
        floor_lock. Engagement only persists while the act is live."""
        now = time.time()
        for s in (room.get("strippers") or {}).values():
            if s["by"] is not None and (now - s.get("last_act_ts", 0.0)) > self._STRIP_ACT_STALE:
                s["state"] = "idle"; s["by"] = None; s["act"] = None

    def _floor_step_roamers(self, room: dict, dt: float) -> None:
        """Advance the server-driven roaming strippers' wander (pure CPU; caller holds
        floor_lock — never await here). An ENGAGED roamer is frozen: the engaging client
        owns her position during the act. Casino roamers wander a confined AABB; street
        roamers (PR4) follow a waypoint loop and wait at curbs for the WALK signal."""
        for s in (room.get("strippers") or {}).values():
            if s.get("kind") != "roam":
                continue
            if s["state"] == "engaged":
                s["anim"] = "idle"  # client drives her during the act
                continue
            if s.get("route"):
                self._roamer_step_route(s, dt)
            elif s.get("area"):
                self._roamer_step_area(s, dt)

    def _roamer_step_area(self, s: dict, dt: float) -> None:
        """Free wander inside the roamer's AABB: walk to a random point, dwell, repeat."""
        area = s["area"]
        s["repath"] = s.get("repath", 0.0) - dt
        tgt = s.get("target")
        if tgt is None or s["repath"] <= 0.0:
            tgt = [random.uniform(area["minX"], area["maxX"]), random.uniform(area["minZ"], area["maxZ"])]
            s["target"] = tgt
            s["repath"] = random.uniform(*self._ROAMER_DWELL)
        self._roamer_walk_to(s, tgt[0], tgt[1], dt)

    def _roamer_step_route(self, s: dict, dt: float) -> None:
        """Follow a waypoint loop; at a curb (`wait` node) hold until the pedestrian WALK
        man for that crossing is lit with enough time to clear, then cross. `crossing`
        latches so she doesn't re-check the signal mid-street (and freeze on a phase flip)."""
        route = s["route"]
        idx = s.get("node", 0) % len(route)
        node = route[idx]
        wait = node.get("wait")
        if wait and not s.get("crossing"):
            # Walk up to the curb first; only check the signal once she's standing on it.
            if not self._roamer_walk_to(s, node["x"], node["z"], dt):
                return
            active, remain = self._ped_walking(wait)
            if active and remain > self._ROAMER_CROSS_GUARD:
                s["crossing"] = True  # green + time to clear → go, ignore the signal until across
                s["node"] = (idx + 1) % len(route)
            else:
                s["anim"] = "idle"  # red / not enough time — wait at the curb
            return
        if self._roamer_walk_to(s, node["x"], node["z"], dt):
            s["crossing"] = False  # reached this waypoint (far curb if we were crossing)
            s["node"] = (idx + 1) % len(route)

    def _roamer_walk_to(self, s: dict, tx: float, tz: float, dt: float) -> bool:
        """Step a roamer toward (tx,tz), facing the travel direction. Returns True once
        she's arrived (within one step). Sets anim walk/idle."""
        dx = tx - s["x"]; dz = tz - s["z"]
        d = math.hypot(dx, dz)
        step = s["speed"] * dt
        if d <= step or d < 1e-6:
            s["x"], s["z"] = tx, tz
            s["anim"] = "idle"
            return True
        s["x"] += dx / d * step
        s["z"] += dz / d * step
        s["ry"] = math.atan2(dx, dz)
        s["anim"] = "walk"
        return False

    @staticmethod
    async def _floor_send(ws, payload) -> None:
        """Fire-and-forget JSON send that never propagates a dead-socket error."""
        try:
            await ws.send_json(payload)
        except Exception:
            pass

    async def _floor_strip_engage(self, pid, ws, sid) -> None:
        """Claim a stripper for an exclusive act. Replies strip_engage_ok/no. One
        engagement per player — claiming frees any other slot this pid owns."""
        async with self.floor_lock:
            room = self.floor_room
            if room is None:
                return
            roster = room.get("strippers") or {}
            s = roster.get(str(sid)[:8]) if sid else None
            if s is None or s["kind"] not in ("floor", "roam"):  # engageable Sapphire girls + roamers
                await self._floor_send(ws, {"type": "strip_engage_no", "sid": sid, "reason": "unknown"})
                return
            if s["by"] == pid:  # idempotent re-claim
                await self._floor_send(ws, {"type": "strip_engage_ok", "sid": s["id"]})
                return
            if s["state"] != "idle":
                await self._floor_send(ws, {"type": "strip_engage_no", "sid": s["id"], "reason": "busy"})
                return
            self._floor_release_by(room, pid)  # enforce one-at-a-time
            s["state"] = "engaged"; s["by"] = pid; s["act"] = None; s["last_act_ts"] = time.time()
            await self._floor_send(ws, {"type": "strip_engage_ok", "sid": s["id"]})

    _STRIP_ROOM_TIP = 1000            # fixed private-room tip the spectator pays the performer
    _STRIP_ROOM_TIP_COOLDOWN = 10.0   # per-tipper rate-limit (anti-farm)

    async def _floor_strip_tip_room(self, pid, ws, request) -> None:
        """A private-room spectator tips the performer. Tipper is debited, the
        performing player credited (capped + rate-limited). Lock discipline:
        snapshot the parties under floor_lock, DROP it, move money under _txn_lock,
        then re-take floor_lock only to fan the bill-rain FX. Never hold floor_lock
        across the awaited currency calls."""
        async with self.floor_lock:
            room = self.floor_room
            conn = room and room["conns"].get(pid)
            if conn is None:
                return
            sroom = (conn.get("pose") or {}).get("striproom")
            if sroom not in (0, 1):
                await self._floor_send(ws, {"type": "strip_tip_no", "reason": "not_in_room"})
                return
            perf_pid = None
            for s in (room.get("strippers") or {}).values():
                act = s.get("act")
                if s["by"] is not None and act and act.get("room") == sroom:
                    perf_pid = s["by"]; break
            perf_conn = room["conns"].get(perf_pid) if perf_pid else None
            if perf_conn is None or perf_pid == pid:
                await self._floor_send(ws, {"type": "strip_tip_no", "reason": "no_performer"})
                return
            tipper_uid, tipper_name = conn["uid"], conn["name"]
            perf_uid, perf_name = perf_conn["uid"], perf_conn["name"]
        now = time.time()
        if now - self._strip_room_tip_at.get(tipper_uid, 0.0) < self._STRIP_ROOM_TIP_COOLDOWN:
            await self._floor_send(ws, {"type": "strip_tip_no", "reason": "cooldown"})
            return
        lb = self._require_lb()
        amount = self._STRIP_ROOM_TIP
        async with self._txn_lock:
            debit = await lb.server_leaderboard.modify_currency(tipper_uid, -amount, allow_negative=False)
            if not debit.get("success"):
                await self._floor_send(ws, {"type": "strip_tip_no", "reason": "funds"})
                return
            self._strip_room_tip_at[tipper_uid] = now
            await lb._record_audited_transaction(
                user_id=tipper_uid,
                user_identity={"username": tipper_name or self._known_name(tipper_uid) or f"user{tipper_uid}"},
                game_key="strip_tip_room", amount_delta=-amount,
                balance_before=debit["previous_balance"], balance_after=debit["new_balance"], outcome="tip_out",
            )
            credit = await lb.server_leaderboard.modify_currency(perf_uid, amount)
            await lb._record_audited_transaction(
                user_id=perf_uid,
                user_identity={"username": perf_name or self._known_name(perf_uid) or f"user{perf_uid}"},
                game_key="strip_tip_room", amount_delta=amount,
                balance_before=credit["previous_balance"], balance_after=credit["new_balance"], outcome="tip_in",
            )
        async with self.floor_lock:
            room = self.floor_room
            if room is not None:
                fx = {"type": "strip_fx", "room": sroom, "kind": "tip", "by": tipper_name}
                for c in list(room["conns"].values()):
                    if (c.get("pose") or {}).get("striproom") == sroom:
                        await self._floor_send(c["ws"], fx)
        await self._floor_send(ws, {"type": "strip_tip_ok", "amount": amount, "new_balance": debit["new_balance"]})

    # Canned spectator comment lines (index-only over the wire — no free text, so
    # there is nothing to moderate). Mirrors the in-world crowd WATCH_LINES vibe.
    _STRIP_SAY_LINES = (
        "🔥🔥", "Damn! 😳", "Get it! 😈", "Woooo! 🙌", "👀👀",
        "Lucky! 😏", "Yeahhh! 🥵", "Work it! 💸", "No way 😮", "💦💦",
    )
    _STRIP_SAY_COOLDOWN = 2.0

    async def _floor_strip_say(self, pid, line) -> None:
        """Relay a canned spectator comment to everyone in the same private room."""
        try:
            idx = int(line)
        except (TypeError, ValueError):
            return
        if not (0 <= idx < len(self._STRIP_SAY_LINES)):
            return
        text = self._STRIP_SAY_LINES[idx]
        async with self.floor_lock:
            room = self.floor_room
            conn = room and room["conns"].get(pid)
            if conn is None:
                return
            uid = conn["uid"]
            now = time.time()
            if now - self._strip_say_at.get(uid, 0.0) < self._STRIP_SAY_COOLDOWN:
                return
            sroom = (conn.get("pose") or {}).get("striproom")
            if sroom not in (0, 1):
                return
            self._strip_say_at[uid] = now
            payload = {"type": "strip_comment", "pid": pid, "name": conn["name"], "text": text}
            for c in list(room["conns"].values()):
                if (c.get("pose") or {}).get("striproom") == sroom:
                    await self._floor_send(c["ws"], payload)

    # Proximity chat: free text, so it gets the full clamp treatment — whitespace
    # collapse + length cap (same idiom as _wheel_clean_label) plus a per-uid
    # cooldown. Delivery is distance-gated so it reads as "earshot", not global.
    _FLOOR_CHAT_COOLDOWN = 1.5
    _FLOOR_CHAT_MAX_LEN = 120
    _FLOOR_CHAT_RADIUS_SQ = 28.0 * 28.0

    async def _floor_chat(self, pid, raw) -> None:
        """Relay a chat line to everyone within earshot on the sender's floor."""
        text = " ".join(str(raw or "").split()).strip()[: self._FLOOR_CHAT_MAX_LEN]
        if not text:
            return
        async with self.floor_lock:
            room = self.floor_room
            conn = room and room["conns"].get(pid)
            if conn is None:
                return
            uid = conn["uid"]
            now = time.time()
            if now - self._floor_chat_at.get(uid, 0.0) < self._FLOOR_CHAT_COOLDOWN:
                return
            self._floor_chat_at[uid] = now
            pose = conn.get("pose") or {}
            px, pz, pf = pose.get("x", 0.0), pose.get("z", 0.0), pose.get("floor", 0)
            payload = {"type": "chat", "pid": pid, "name": conn["name"], "text": text}
            for c in list(room["conns"].values()):
                if c is not conn:  # sender always hears themselves (echo confirms send)
                    cp = c.get("pose") or {}
                    if cp.get("floor", 0) != pf:
                        continue
                    dx = cp.get("x", 0.0) - px
                    dz = cp.get("z", 0.0) - pz
                    if dx * dx + dz * dz > self._FLOOR_CHAT_RADIUS_SQ:
                        continue
                await self._floor_send(c["ws"], payload)

    # ── Shared multiplayer blackjack tables (in-world felt) ──────────────────
    # Two felt tables on the walkable floor are GENUINELY shared rooms: everyone
    # seated plays one live blackjack round together against the same dealer.
    # The machine rides the existing floor room (no new socket): state lives in
    # room["tables"][tid], is advanced from _floor_loop (like the roamers) and
    # the per-table view rides the 12 Hz snapshot as snapshot["tables"].
    # Money: bets are debited at bet time (no audit — mirrors the solo blackjack
    # deal debit), and the whole round settles per player via _settle_simple
    # under the "visualblackjack" game key at payout. Lock discipline mirrors
    # the strip tips: validate/mutate room state under floor_lock, NEVER hold it
    # across a currency call — drop it, move money under _txn_lock, re-take it.
    TABLE_STATION_IDS = frozenset({"blackjack2", "nug_t0_0"})
    TABLE_MAX_SEATS = 5
    TABLE_BET_MIN = 1
    TABLE_BET_MAX = 1_000_000
    TABLE_BETTING_SECS = 12.0   # betting window once the FIRST bet lands
    TABLE_TURN_SECS = 20.0      # per-turn act window (auto-stand on timeout)
    TABLE_DEALER_SECS = 2.0     # brief pause showing the dealer's draw
    TABLE_PAYOUT_SECS = 6.0     # results on screen before the next round
    TABLE_SHOE_DECKS = 4
    TABLE_SHOE_RESHUFFLE = 52   # reshuffle when fewer cards remain in the shoe

    def _table_new_shoe(self) -> list[dict]:
        """A shuffled 4-deck shoe of solo-blackjack-format cards ({rank, suit})."""
        shoe = [
            {"rank": rk, "suit": s}
            for _ in range(self.TABLE_SHOE_DECKS)
            for s in BJ_SUITS for rk in BJ_RANKS
        ]
        random.shuffle(shoe)
        return shoe

    def _table_new(self, tid: str) -> dict:
        return {
            "id": tid, "state": "betting", "ends_at": None,
            "shoe": self._table_new_shoe(), "dealer": [], "turn": None,
            "seats": {},  # pid -> seat, insertion order == turn order
        }

    def _table_draw(self, t: dict) -> dict:
        """Pop a card, refilling the shoe if it somehow runs dry mid-round."""
        if not t["shoe"]:
            t["shoe"] = self._table_new_shoe()
        return t["shoe"].pop()

    def _floor_table_find(self, room: dict, pid) -> "tuple[str, dict] | None":
        """The (tid, table) this pid is seated at, if any (one table per player)."""
        for tid, t in (room.get("tables") or {}).items():
            if pid in t["seats"]:
                return tid, t
        return None

    def _table_advance_turn(self, t: dict) -> None:
        """Move `turn` to the next undone betting seat (join order); when nobody
        is left to act the dealer draws (stands on all 17s, soft included — same
        `< 17` loop as the solo engine) and the table enters the dealer phase."""
        seats = list(t["seats"].values())
        start = 0
        if t["turn"] is not None:
            pids = [s["pid"] for s in seats]
            if t["turn"] in pids:
                start = pids.index(t["turn"]) + 1
        for s in seats[start:]:
            if s["bet"] > 0 and not s["done"]:
                t["turn"] = s["pid"]
                t["ends_at"] = time.time() + self.TABLE_TURN_SECS
                return
        t["turn"] = None
        t["state"] = "dealer"
        while calculate_bj_score(t["dealer"]) < 17:
            t["dealer"].append(self._table_draw(t))
        t["ends_at"] = time.time() + self.TABLE_DEALER_SECS

    def _table_deal(self, t: dict) -> None:
        """Betting window closed → deal everyone with a bet and start the turns."""
        if len(t["shoe"]) < self.TABLE_SHOE_RESHUFFLE:
            t["shoe"] = self._table_new_shoe()
        t["dealer"] = [self._table_draw(t), self._table_draw(t)]
        for s in t["seats"].values():
            if s["bet"] > 0:
                s["cards"] = [self._table_draw(t), self._table_draw(t)]
                # A natural 21 auto-stands (it can't be improved; pays 3:2 at payout).
                s["done"] = calculate_bj_score(s["cards"]) == 21
        t["state"] = "acting"
        t["turn"] = None
        self._table_advance_turn(t)  # → first eligible seat, or straight to dealer

    def _table_results(self, t: dict) -> list[dict]:
        """Compare every betting hand to the dealer, stamp result/net on the
        seats, and return the settle jobs (run OUTSIDE floor_lock). Blackjack
        (2-card 21, not doubled) pays 3:2; a push refunds the stake."""
        ds = calculate_bj_score(t["dealer"])
        dealer_natural = ds == 21 and len(t["dealer"]) == 2
        jobs = []
        for s in t["seats"].values():
            if s["bet"] <= 0:
                continue
            sc = calculate_bj_score(s["cards"])
            natural = sc == 21 and len(s["cards"]) == 2 and not s["doubled"]
            if natural and not dealer_natural:
                res, net = "blackjack", round(1.5 * s["bet"])
            elif sc > 21 or (dealer_natural and not natural):
                res, net = "loss", -s["bet"]
            elif ds > 21 or sc > ds:
                res, net = "win", s["bet"]
            elif sc < ds:
                res, net = "loss", -s["bet"]
            else:
                res, net = "push", 0
            s["result"], s["net"] = res, net
            jobs.append({"tid": t["id"], "pid": s["pid"], "uid": s["uid"],
                         "name": s["name"], "net": net, "wagered": s["bet"]})
        return jobs

    def _table_reset_round(self, t: dict) -> None:
        """Payout over → back to betting. Seats persist; leavers are removed."""
        for pid in [p for p, s in t["seats"].items() if s.get("left")]:
            t["seats"].pop(pid, None)
        for s in t["seats"].values():
            s.update(bet=0, cards=[], done=False, doubled=False, result=None, net=None)
        t.update(state="betting", ends_at=None, dealer=[], turn=None)

    def _floor_tables_step(self, room: dict) -> list[dict]:
        """Advance every table's phase machine (pure CPU; caller holds floor_lock
        — never await here). Returns settle jobs when a table reaches payout."""
        jobs: list[dict] = []
        now = time.time()
        for tid, t in list((room.get("tables") or {}).items()):
            st, ends = t["state"], t["ends_at"]
            if ends is None or now < ends:
                continue
            if st == "betting":
                if any(s["bet"] > 0 for s in t["seats"].values()):
                    self._table_deal(t)
                else:
                    t["ends_at"] = None  # every better left — reopen betting
            elif st == "acting":
                # Turn timeout → auto-stand the slowpoke and move on.
                seat = t["seats"].get(t["turn"])
                if seat is not None:
                    seat["done"] = True
                self._table_advance_turn(t)
            elif st == "dealer":
                t["state"] = "payout"
                t["ends_at"] = now + self.TABLE_PAYOUT_SECS
                jobs.extend(self._table_results(t))
            elif st == "payout":
                self._table_reset_round(t)
                if not t["seats"]:
                    room["tables"].pop(tid, None)
        return jobs

    def _floor_table_view(self, t: dict) -> dict:
        """Client view of one table. The dealer's hole card is masked as
        {rank:"?", suit:"?"} until the dealer phase (the client renders "?" as a
        face-down back, same as the solo blackjack) — no secrets leak earlier."""
        st = t["state"]
        hide = st in ("betting", "acting")
        dealer = t["dealer"]
        if hide and len(dealer) >= 2:
            dealer = [dealer[0], {"rank": "?", "suit": "?"}]
        ends = t["ends_at"]
        return {
            "state": st,
            "ends_in": round(max(0.0, ends - time.time()), 1) if ends is not None else None,
            "turn": t["turn"],
            "dealer": dealer,
            "dealer_score": calculate_bj_score(t["dealer"]) if (not hide and t["dealer"]) else None,
            "seats": [{
                "pid": s["pid"], "name": s["name"], "bet": s["bet"],
                "cards": s["cards"],
                "score": calculate_bj_score(s["cards"]) if s["cards"] else 0,
                "done": s["done"], "result": s["result"], "net": s["net"],
            } for s in t["seats"].values()],
        }

    def _floor_table_drop(self, room: dict, pid) -> list[dict]:
        """Remove/park pid's seat on leave or disconnect. Caller holds floor_lock.
        Returns refund jobs (run them AFTER releasing the lock):
        - betting: undealt bet → refund + seat removed;
        - acting/dealer with a dealt hand: the seat is parked (left + auto-stand)
          so the stake still settles fairly at payout (mirrors the marble race);
        - payout / no stake: seat removed (already settled / nothing at risk)."""
        refunds: list[dict] = []
        tables = room.get("tables") or {}
        for tid, t in list(tables.items()):
            seat = t["seats"].get(pid)
            if seat is None:
                continue
            if t["state"] == "betting":
                if seat["bet"] > 0:
                    refunds.append({"uid": seat["uid"], "amount": seat["bet"], "name": seat["name"]})
                t["seats"].pop(pid, None)
            elif t["state"] in ("acting", "dealer") and seat["bet"] > 0:
                seat["left"] = True
                if not seat["done"]:
                    seat["done"] = True
                if t["turn"] == pid:
                    self._table_advance_turn(t)
            else:
                t["seats"].pop(pid, None)
            if not t["seats"]:
                tables.pop(tid, None)
        return refunds

    def _floor_tables_abandon(self, room: dict) -> list[dict]:
        """Room teardown (last player gone): the loop dies, so any still-unsettled
        stake mid-round is refunded rather than stranded. Payout-phase seats keep
        their in-flight settle task instead (results already dispatched)."""
        refunds: list[dict] = []
        for t in (room.get("tables") or {}).values():
            if t["state"] in ("betting", "acting", "dealer"):
                for s in t["seats"].values():
                    if s["bet"] > 0 and s["result"] is None:
                        refunds.append({"uid": s["uid"], "amount": s["bet"], "name": s["name"]})
            t["seats"].clear()
        (room.get("tables") or {}).clear()
        return refunds

    async def _floor_table_refund(self, job: dict) -> None:
        """Give back an undealt/unsettled stake (no audit — the debit wasn't
        audited either; only resolved rounds hit the audit log, like solo)."""
        try:
            lb = self._require_lb()
            async with self._txn_lock:
                await lb.server_leaderboard.modify_currency(job["uid"], job["amount"])
        except Exception:
            logger.exception("Shared blackjack refund failed")

    async def _floor_tables_settle(self, jobs: list[dict]) -> None:
        """Settle one payout's jobs via _settle_simple (visualblackjack,
        profit_only — push refunds the stake unscaled, buff parity with the solo
        game). Runs as its own task so a floor-loop cancel can't strand money."""
        lb = self._require_lb()
        for job in jobs:
            result = {"net": job["net"]}
            try:
                async with self._txn_lock:
                    nb, _aid, _buff = await self._settle_simple(
                        job["uid"], {"username": job["name"] or self._known_name(job["uid"]) or f"user{job['uid']}"},
                        "visualblackjack", job["net"], job["wagered"],
                        result=result, profit_only=True,
                    )
            except Exception:
                logger.exception("Shared blackjack settle failed")
                continue
            # Reflect the effective net (buffs may scale it) back onto the seat
            # so the payout view shows what was actually paid.
            async with self.floor_lock:
                room = self.floor_room
                t = (room.get("tables") or {}).get(job["tid"]) if room else None
                seat = t["seats"].get(job["pid"]) if t else None
                if seat is not None and seat["uid"] == job["uid"]:
                    seat["net"] = result["net"]

    async def _floor_table_sit(self, pid, ws, tid) -> None:
        """Take a seat at a shared table (max 5, one table per player). Sitting
        is free — betting is a separate, explicit step. Re-sitting your own
        parked (left) seat mid-round simply un-parks it."""
        async with self.floor_lock:
            room = self.floor_room
            conn = room and room["conns"].get(pid)
            if conn is None:
                return
            tid = str(tid or "")[:32]
            if tid not in self.TABLE_STATION_IDS:
                await self._floor_send(ws, {"type": "table_no", "reason": "unknown_table"})
                return
            cur = self._floor_table_find(room, pid)
            if cur is not None:
                if cur[0] == tid:  # idempotent re-sit (also un-parks a left seat)
                    cur[1]["seats"][pid]["left"] = False
                    await self._floor_send(ws, {"type": "table_ok", "action": "sit", "table": tid})
                else:
                    await self._floor_send(ws, {"type": "table_no", "reason": "already_seated"})
                return
            tables = room.setdefault("tables", {})
            t = tables.get(tid)
            if t is None:
                t = tables[tid] = self._table_new(tid)
            if len(t["seats"]) >= self.TABLE_MAX_SEATS:
                await self._floor_send(ws, {"type": "table_no", "reason": "table_full"})
                return
            t["seats"][pid] = {
                "pid": pid, "uid": conn["uid"], "name": conn["name"], "bet": 0,
                "cards": [], "done": False, "doubled": False,
                "result": None, "net": None, "left": False,
            }
            await self._floor_send(ws, {"type": "table_ok", "action": "sit", "table": tid})

    async def _floor_table_leave(self, pid, ws) -> None:
        refunds: list[dict] = []
        async with self.floor_lock:
            room = self.floor_room
            if room is None:
                return
            refunds = self._floor_table_drop(room, pid)
            if ws is not None:
                await self._floor_send(ws, {"type": "table_ok", "action": "leave"})
        for job in refunds:
            await self._floor_table_refund(job)

    async def _floor_table_bet(self, pid, ws, amount) -> None:
        """Place the one bet of the round (debited immediately). The first bet
        arms the 12s betting window. Never holds floor_lock across the debit —
        if the round dealt (or the seat vanished) meanwhile, the debit refunds."""
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            amount = 0
        if not (self.TABLE_BET_MIN <= amount <= self.TABLE_BET_MAX):
            await self._floor_send(ws, {"type": "table_no", "reason": "bad_amount"})
            return
        async with self.floor_lock:
            room = self.floor_room
            found = self._floor_table_find(room, pid) if room else None
            if found is None:
                await self._floor_send(ws, {"type": "table_no", "reason": "not_seated"})
                return
            tid, t = found
            seat = t["seats"][pid]
            if t["state"] != "betting":
                await self._floor_send(ws, {"type": "table_no", "reason": "not_betting"})
                return
            if seat["bet"] > 0:
                await self._floor_send(ws, {"type": "table_no", "reason": "already_bet"})
                return
            uid = seat["uid"]
        lb = self._require_lb()
        async with self._txn_lock:
            debit = await lb.server_leaderboard.modify_currency(uid, -amount, allow_negative=False)
        if not debit.get("success"):
            await self._floor_send(ws, {"type": "table_no", "reason": "funds"})
            return
        stale = False
        async with self.floor_lock:
            room = self.floor_room
            t = (room.get("tables") or {}).get(tid) if room else None
            seat = t["seats"].get(pid) if t else None
            if seat is None or seat["uid"] != uid or t["state"] != "betting" or seat["bet"] > 0 or seat.get("left"):
                stale = True
            else:
                seat["bet"] = amount
                if t["ends_at"] is None:  # first bet of the round arms the window
                    t["ends_at"] = time.time() + self.TABLE_BETTING_SECS
        if stale:
            await self._floor_table_refund({"uid": uid, "amount": amount})
            await self._floor_send(ws, {"type": "table_no", "reason": "not_betting"})
        else:
            await self._floor_send(ws, {"type": "table_ok", "action": "bet",
                                        "amount": amount, "new_balance": debit["new_balance"]})

    async def _floor_table_act(self, pid, ws, action) -> None:
        """hit / stand / double, only on your turn. Double debits the extra
        stake first (strip-tip lock pattern) then re-validates — a turn that
        timed out during the debit refunds instead of acting."""
        action = str(action or "")
        if action not in ("hit", "stand", "double"):
            await self._floor_send(ws, {"type": "table_no", "reason": "bad_action"})
            return
        async with self.floor_lock:
            room = self.floor_room
            found = self._floor_table_find(room, pid) if room else None
            if found is None:
                await self._floor_send(ws, {"type": "table_no", "reason": "not_seated"})
                return
            tid, t = found
            seat = t["seats"][pid]
            if t["state"] != "acting" or t["turn"] != pid:
                await self._floor_send(ws, {"type": "table_no", "reason": "not_your_turn"})
                return
            if action == "hit":
                seat["cards"].append(self._table_draw(t))
                if calculate_bj_score(seat["cards"]) >= 21:  # bust or 21 auto-stands
                    seat["done"] = True
                    self._table_advance_turn(t)
                else:
                    t["ends_at"] = time.time() + self.TABLE_TURN_SECS
                await self._floor_send(ws, {"type": "table_ok", "action": "act"})
                return
            if action == "stand":
                seat["done"] = True
                self._table_advance_turn(t)
                await self._floor_send(ws, {"type": "table_ok", "action": "act"})
                return
            # double — only on the first two cards, once.
            if len(seat["cards"]) != 2 or seat["doubled"]:
                await self._floor_send(ws, {"type": "table_no", "reason": "cannot_double"})
                return
            uid, extra = seat["uid"], seat["bet"]
        lb = self._require_lb()
        async with self._txn_lock:
            debit = await lb.server_leaderboard.modify_currency(uid, -extra, allow_negative=False)
        if not debit.get("success"):
            await self._floor_send(ws, {"type": "table_no", "reason": "funds"})
            return
        stale = False
        async with self.floor_lock:
            room = self.floor_room
            t = (room.get("tables") or {}).get(tid) if room else None
            seat = t["seats"].get(pid) if t else None
            if (seat is None or seat["uid"] != uid or t["state"] != "acting"
                    or t["turn"] != pid or len(seat["cards"]) != 2 or seat["doubled"]):
                stale = True
            else:
                seat["doubled"] = True
                seat["bet"] += extra  # total stake; a win now nets the doubled bet
                seat["cards"].append(self._table_draw(t))
                seat["done"] = True
                self._table_advance_turn(t)
        if stale:
            await self._floor_table_refund({"uid": uid, "amount": extra})
            await self._floor_send(ws, {"type": "table_no", "reason": "not_your_turn"})
        else:
            await self._floor_send(ws, {"type": "table_ok", "action": "act",
                                        "new_balance": debit["new_balance"]})

    async def handle_floor_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            look = self._floor_clean_look(first.get("look"))

            async with self.floor_lock:
                room = self.floor_room
                # Reconnect: rebind this uid's existing presence to the new socket.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room else None
                if existing is not None:
                    pid = existing
                    room["conns"][pid]["look"] = look
                else:
                    if room is None:
                        room = {"conns": {}, "loop": None, "strippers": self._seed_strippers()}
                        self.floor_room = room
                    self._floor_seat_seq += 1
                    pid = f"fl{self._floor_seat_seq}"
                    room["conns"][pid] = {
                        "ws": ws, "uid": uid, "name": name, "look": look,
                        "pose": {"x": 0.0, "z": 0.0, "ry": 0.0, "floor": 0, "y": 0.0, "anim": "idle", "vice": None, "station": None, "dance": None},
                    }
                    if not room.get("loop") or room["loop"].done():
                        room["loop"] = asyncio.create_task(self._floor_loop(room))
                # Send an immediate snapshot so the joiner sees the hall at once.
                await ws.send_json(self._floor_snapshot(pid))

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                if mtype == "pose":
                    # Hot path — store the latest pose; the loop owns broadcasts.
                    async with self.floor_lock:
                        room = self.floor_room
                        conn = room and room["conns"].get(pid)
                        if conn is not None:
                            self._floor_apply_pose(conn, data)
                            # Mirror the act onto the engaged stripper so observers
                            # render the partner avatar. Only the OWNER of a stripper
                            # may drive her act (anti-spoof); otherwise drop it.
                            act = conn["pose"].get("act")
                            roster = room.get("strippers") or {}
                            if act is not None:
                                s = roster.get(act["sid"])
                                if s is not None and s["by"] == pid:
                                    s["act"] = act; s["last_act_ts"] = time.time()
                                else:
                                    conn["pose"]["act"] = None  # not yours — strip it
                            else:
                                # Performer cleared their act — clear it on their slot(s).
                                for s in roster.values():
                                    if s["by"] == pid:
                                        s["act"] = None
                elif mtype == "look":
                    async with self.floor_lock:
                        room = self.floor_room
                        conn = room and room["conns"].get(pid)
                        if conn is not None:
                            conn["look"] = self._floor_clean_look(data.get("look"))
                elif mtype == "strip_engage":
                    await self._floor_strip_engage(pid, ws, data.get("sid"))
                elif mtype == "strip_release":
                    async with self.floor_lock:
                        room = self.floor_room
                        if room is not None:
                            self._floor_release_by(room, pid)
                elif mtype == "strip_tip_room":
                    await self._floor_strip_tip_room(pid, ws, request)
                elif mtype == "strip_say":
                    await self._floor_strip_say(pid, data.get("line"))
                elif mtype == "chat":
                    await self._floor_chat(pid, data.get("text"))
                elif mtype == "race_join":
                    await self._floor_race_join(pid, data.get("laps"))
                elif mtype == "race_leave":
                    async with self.floor_lock:
                        room = self.floor_room
                        if room is not None:
                            self._floor_race_drop(room, pid)
                elif mtype == "race_lap":
                    await self._floor_race_lap(pid, data.get("ms"))
                elif mtype == "race_sector":
                    await self._floor_race_sector(pid, data.get("i"), data.get("ms"))
                elif mtype == "table_sit":
                    await self._floor_table_sit(pid, ws, data.get("table"))
                elif mtype == "table_leave":
                    await self._floor_table_leave(pid, ws)
                elif mtype == "table_bet":
                    await self._floor_table_bet(pid, ws, data.get("amount"))
                elif mtype == "table_act":
                    await self._floor_table_act(pid, ws, data.get("action"))
                elif mtype == "leave":
                    break
        except Exception:
            logger.exception("Casino floor WS error")
        finally:
            if pid is not None:
                refunds: list[dict] = []
                async with self.floor_lock:
                    room = self.floor_room
                    # Skip teardown if a reconnect already took over this presence.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        # Critical leak guard: free any stripper this player engaged.
                        # (A reconnect keeps the same pid, so the slot stays validly
                        # owned and is NOT freed here — _mp_conn_owned gates that.)
                        self._floor_release_by(room, pid)
                        self._floor_race_drop(room, pid)  # dropped racers leave the grid
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._floor_broadcast()
                        else:
                            loop = room.get("loop")
                            if loop is not None:
                                loop.cancel()
                            # The stepping loop dies with the room — refund any
                            # still-unsettled stakes instead of stranding them.
                            refunds += self._floor_tables_abandon(room)
                            self.floor_room = None
                for job in refunds:
                    await self._floor_table_refund(job)
        return ws

    # ── Steam linking (shared with the !steam command via self.lb) ────────
    async def _steam_summary_into(self, lb, sid: str, out: dict) -> None:
        """Best-effort: fold persona name / avatar / visibility into a response."""
        if not (sid and lb.steam_api.configured):
            return
        try:
            s = await lb.steam_api.get_summary(sid)
        except SteamAPIError:
            return
        out["name"] = s["name"]
        out["avatar"] = s["avatar"]
        out["profile_url"] = s["url"]
        out["public"] = s["public"]

    async def handle_steam_get(self, request: web.Request) -> web.Response:
        """The caller's linked Steam id (+ persona summary when configured)."""
        claimed = request.query.get("user_id")
        claimed = self._parse_user_id(claimed) if claimed is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        sid = lb.steam_links.get(uid)
        out = {"user_id": uid, "steam_id": sid, "linked": bool(sid),
               "configured": lb.steam_api.configured}
        await self._steam_summary_into(lb, sid, out)
        return web.json_response(out)

    async def handle_steam_link(self, request: web.Request) -> web.Response:
        """Link a SteamID64 / profile URL / vanity name to the caller."""
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        raw = str(body.get("input") or body.get("steam_id") or "").strip()
        if not raw:
            return web.json_response(
                {"success": False, "reason": "Enter a SteamID64, profile URL, or vanity name."}, status=400)
        try:
            sid = await lb.steam_api.resolve(raw)
        except SteamNotConfigured:
            kind, val = SteamAPI.parse_input(raw)
            if kind != "id64":
                return web.json_response(
                    {"success": False, "reason": "Steam name lookup isn't configured — enter your numeric SteamID64."},
                    status=400)
            sid = val
        except SteamNotFound as exc:
            return web.json_response({"success": False, "reason": str(exc)}, status=404)
        except SteamAPIError as exc:
            return web.json_response({"success": False, "reason": str(exc)}, status=502)
        await lb.steam_links.set_link(uid, sid)
        out = {"success": True, "user_id": uid, "steam_id": sid, "linked": True,
               "configured": lb.steam_api.configured}
        await self._steam_summary_into(lb, sid, out)
        return web.json_response(out)

    async def handle_steam_unlink(self, request: web.Request) -> web.Response:
        body = await self._read_json(request)
        claimed = self._parse_user_id(body["user_id"]) if body.get("user_id") is not None else None
        uid, _, _ = await self._resolve_user(request, claimed)
        lb = self._require_lb()
        await lb.steam_links.remove_link(uid)
        return web.json_response({"success": True, "user_id": uid, "linked": False})

    # ── Custom Wheel (non-gambling shared lobby) ──────────────────────────
    # One shared room. The "wheelmaster" (oldest live connection) owns the item
    # list + theme + the spin; everyone else can PROPOSE items the master accepts
    # or denies. No stake/economy — purely social. Spins are server-authoritative
    # (the server picks the winning index so every client lands on the same item).
    # Keep in sync with THEMES/THEME_ORDER in
    # activity/src/games/custom_wheel/themes.ts (and the `.cw-theme-<key>` CSS).
    # The last four are the anime/sakura set, matching the Casino Experience's
    # anime world style.
    WHEEL_THEMES = ("classic", "neon", "casino", "sunset", "forest",
                    "sakura", "yozakura", "matcha", "koi")
    WHEEL_MAX_ITEMS = 30
    WHEEL_MAX_PROPOSALS = 30
    WHEEL_MAX_LABEL = 60
    WHEEL_SPIN_MS = 5200

    def _wheel_clean_label(self, raw) -> "str | None":
        if not isinstance(raw, str):
            return None
        s = " ".join(raw.split()).strip()[: self.WHEEL_MAX_LABEL]
        return s or None

    def _wheel_saved_for(self, uid) -> list[dict]:
        """The recipient's saved-wheel slots, trimmed to what the bar renders.
        Labels are deliberately NOT sent — the bar only shows name/count/theme,
        and the items come back on load (server-side), so a lobby full of people
        never ships everyone's saved lineups over the wire."""
        if uid is None:
            return []
        return [
            {"id": p["id"], "name": p["name"], "count": len(p["items"]),
             "theme": p["theme"], "saved_at": p["saved_at"]}
            for p in self.wheel_presets.list_for(uid)
        ]

    def _wheel_state_for(self, room: dict, pid: str) -> dict:
        steam_api = getattr(self.lb, "steam_api", None)
        return {
            "type": "state",
            "you": pid,
            "master": room["master"],
            "is_master": room["master"] == pid,
            "players": [
                {"pid": p, "name": c["name"], "linked": bool(c.get("steam"))}
                for p, c in room["conns"].items()
            ],
            "items": [{"id": it["id"], "label": it["label"]} for it in room["items"]],
            "proposals": [
                {"id": pr["id"], "label": pr["label"], "by": pr["by_name"], "mine": pr["by_pid"] == pid}
                for pr in room["proposals"]
            ],
            "spin": room["spin"],
            "theme": room["theme"],
            # Steam (v2): whether the server can fetch libraries, and your own link.
            "steam_configured": bool(steam_api and steam_api.configured),
            "you_linked": bool(room["conns"].get(pid, {}).get("steam")),
            # Saved wheels (v4) — private to this recipient (the frame is per-pid).
            "saved": self._wheel_saved_for(room["conns"].get(pid, {}).get("uid")),
            "saved_max": self.wheel_presets.max_per_user,
        }

    def _wheel_lookup_steam(self, uid: int):
        """The caller's linked SteamID64 (or None) — read from the shared store."""
        links = getattr(self.lb, "steam_links", None)
        return links.get(uid) if links is not None else None

    async def _wheel_send_shared(self, ws, pid: str) -> None:
        """Compute the intersection of owned games across the lobby's linked
        players and send it to the requesting wheelmaster. Steam calls run OUTSIDE
        the wheel lock (they're cached but can be slow), so other lobby actions
        aren't blocked. Private libraries don't zero the intersection — they're
        skipped and reported so the master can see who to nudge."""
        steam_api = getattr(self.lb, "steam_api", None)
        # Snapshot the linked ids under the lock, then release it for the API calls.
        async with self.wheel_lock:
            room = self.wheel_room
            conn = room and room["conns"].get(pid)
            if room is None or conn is None or room["master"] != pid:
                return
            linked, unlinked = [], []
            for c in room["conns"].values():
                (linked.append(c["steam"]) if c.get("steam") else unlinked.append(c["name"]))
        if steam_api is None or not steam_api.configured:
            await ws.send_json({"type": "shared_games", "configured": False, "games": [],
                                "linked": 0, "unlinked": unlinked})
            return
        ids = list(dict.fromkeys(linked))  # de-dupe, preserve order
        if not ids:
            await ws.send_json({"type": "shared_games", "configured": True, "games": [],
                                "linked": 0, "unlinked": unlinked,
                                "error": "Nobody in the lobby has linked Steam yet."})
            return
        libs, private = [], 0
        try:
            for sid in ids:
                games = await steam_api.get_owned_games(sid)
                if games:
                    libs.append({g["appid"]: g["name"] for g in games})
                else:
                    private += 1
        except SteamAPIError as exc:
            await ws.send_json({"type": "shared_games", "configured": True, "games": [],
                                "error": str(exc), "linked": len(ids), "unlinked": unlinked})
            return
        if not libs:
            shared = []
        else:
            common = set(libs[0])
            for lib in libs[1:]:
                common &= set(lib)
            shared = sorted(
                ({"appid": a, "name": libs[0][a]} for a in common),
                key=lambda g: g["name"].lower(),
            )[:200]
        await ws.send_json({"type": "shared_games", "configured": True, "games": shared,
                            "linked": len(ids), "private": private, "unlinked": unlinked})

    async def _wheel_send_state(self, ws, pid: str) -> None:
        """Refresh ONE client. Saved-wheel changes are private to the person who
        made them, so they don't warrant a lobby-wide broadcast."""
        async with self.wheel_lock:
            room = self.wheel_room
            if room is None or pid not in room["conns"]:
                return
            state = self._wheel_state_for(room, pid)
        try:
            await ws.send_json(state)
        except Exception:
            pass

    async def _wheel_save_preset(self, ws, pid: str, raw_name) -> None:
        """Snapshot the room's items + theme into one of the caller's slots.

        Runs OUTSIDE the wheel lock (like shared_games) because it writes JSON:
        the room is snapshotted under the lock, then the store's own lock and
        atomic write take over. Anyone can save — it's a copy into their own
        private slots — but only the wheelmaster can load one back."""
        async with self.wheel_lock:
            room = self.wheel_room
            conn = room and room["conns"].get(pid)
            if room is None or conn is None:
                return
            uid = conn["uid"]
            labels = [it["label"] for it in room["items"]]
            theme = room["theme"]
        if not labels:
            await ws.send_json({"type": "error", "error": "Nothing to save — the wheel is empty."})
            return
        name = raw_name if isinstance(raw_name, str) else ""
        res = await self.wheel_presets.save(uid, name=name, items=labels, theme=theme)
        if not res.get("success"):
            await ws.send_json({
                "type": "error",
                "error": (f"You already have {self.wheel_presets.max_per_user} saved wheels — "
                          "delete one first (or re-use its name to overwrite it)."),
            })
            return
        await self._wheel_send_state(ws, pid)

    def _wheel_load_preset(self, room: dict, uid, preset_id) -> bool:
        """Replace the room's wheel with one of `uid`'s OWN saves (ids are looked
        up under their uid, so a guessed id can't pull someone else's wheel).

        The old `spin` indexes the OLD items, so it's cleared — clients drop the
        stale result banner when spin goes null. Returns False when there's no
        such save, so the caller can skip the broadcast."""
        preset = self.wheel_presets.find(uid, preset_id)
        if not preset:
            return False
        room["items"] = []
        for label in preset["items"]:
            self._wheel_add_item(room, label)
        if preset.get("theme") in self.WHEEL_THEMES:
            room["theme"] = preset["theme"]
        room["spin"] = None
        return True

    async def _wheel_delete_preset(self, ws, pid: str, preset_id) -> None:
        """Drop one of the caller's own slots (ids are looked up under their uid,
        so nobody can delete someone else's save by guessing an id)."""
        async with self.wheel_lock:
            room = self.wheel_room
            conn = room and room["conns"].get(pid)
            if conn is None:
                return
            uid = conn["uid"]
        if await self.wheel_presets.delete(uid, preset_id):
            await self._wheel_send_state(ws, pid)

    async def _wheel_broadcast(self) -> None:
        room = self.wheel_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                await conn["ws"].send_json(self._wheel_state_for(room, pid))
            except Exception:
                pass

    def _wheel_add_item(self, room: dict, label: str) -> bool:
        if len(room["items"]) >= self.WHEEL_MAX_ITEMS:
            return False
        self._wheel_item_seq += 1
        room["items"].append({"id": f"wi{self._wheel_item_seq}", "label": label})
        return True

    @staticmethod
    def _wheel_next_master(room: dict) -> "str | None":
        """The deterministic successor wheelmaster: the longest-present remaining
        connection. `conns` is insertion-ordered by join time (reconnects reuse
        the original pid/slot), so the first key is the oldest member. Returns
        None when the lobby is empty."""
        return next(iter(room["conns"]), None)

    async def handle_wheel_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            steam = self._wheel_lookup_steam(uid)  # their linked SteamID64, if any

            async with self.wheel_lock:
                room = self.wheel_room
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    room["conns"][pid]["steam"] = steam  # refresh in case they linked since
                else:
                    self._wheel_seat_seq += 1
                    pid = f"wh{self._wheel_seat_seq}"
                    if room is None:
                        room = {"master": pid, "conns": {}, "items": [],
                                "proposals": [], "spin": None, "theme": "classic"}
                        self.wheel_room = room
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name, "steam": steam}
                await self._wheel_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                if mtype == "leave":
                    break
                if mtype == "shared_games":
                    # Steam library intersection — runs OUTSIDE the lock (API calls).
                    await self._wheel_send_shared(ws, pid)
                    continue
                if mtype == "save_wheel":
                    # Saved wheels write JSON — also OUTSIDE the lock.
                    await self._wheel_save_preset(ws, pid, data.get("name"))
                    continue
                if mtype == "delete_wheel":
                    await self._wheel_delete_preset(ws, pid, data.get("id"))
                    continue
                async with self.wheel_lock:
                    room = self.wheel_room
                    conn = room and room["conns"].get(pid)
                    if room is None or conn is None:
                        break
                    is_master = room["master"] == pid
                    changed = True
                    if mtype == "add_item" and is_master:
                        label = self._wheel_clean_label(data.get("label"))
                        changed = bool(label) and self._wheel_add_item(room, label)
                    elif mtype == "add_items" and is_master:
                        labels = data.get("labels")
                        added = 0
                        if isinstance(labels, list):
                            for raw in labels[: self.WHEEL_MAX_ITEMS]:
                                lab = self._wheel_clean_label(raw)
                                if lab and self._wheel_add_item(room, lab):
                                    added += 1
                        changed = added > 0
                    elif mtype == "refresh_steam":
                        # The player linked/unlinked Steam mid-lobby — re-read it.
                        conn["steam"] = self._wheel_lookup_steam(conn["uid"])
                    elif mtype == "remove_item" and is_master:
                        rid = data.get("id")
                        before = len(room["items"])
                        room["items"] = [it for it in room["items"] if it["id"] != rid]
                        changed = len(room["items"]) != before
                    elif mtype == "clear_items" and is_master:
                        room["items"] = []
                    elif mtype == "load_wheel" and is_master:
                        # Restore one of the master's OWN saved wheels. A read-only
                        # store lookup, so it can stay inside the lock.
                        changed = self._wheel_load_preset(room, conn["uid"], data.get("id"))
                    elif mtype == "propose":
                        label = self._wheel_clean_label(data.get("label"))
                        if not label:
                            changed = False
                        elif is_master:
                            # The master doesn't need to propose — just add directly.
                            changed = self._wheel_add_item(room, label)
                        elif len(room["proposals"]) < self.WHEEL_MAX_PROPOSALS:
                            self._wheel_item_seq += 1
                            room["proposals"].append({
                                "id": f"wp{self._wheel_item_seq}", "label": label,
                                "by_pid": pid, "by_name": conn["name"],
                            })
                        else:
                            changed = False
                    elif mtype == "accept" and is_master:
                        prop = next((p for p in room["proposals"] if p["id"] == data.get("id")), None)
                        if prop and self._wheel_add_item(room, prop["label"]):
                            room["proposals"] = [p for p in room["proposals"] if p["id"] != prop["id"]]
                        else:
                            changed = False
                    elif mtype == "deny" and is_master:
                        before = len(room["proposals"])
                        room["proposals"] = [p for p in room["proposals"] if p["id"] != data.get("id")]
                        changed = len(room["proposals"]) != before
                    elif mtype == "shuffle" and is_master:
                        # Randomize the wheel order; no-op below 2 items.
                        if len(room["items"]) >= 2:
                            random.shuffle(room["items"])
                        else:
                            changed = False
                    elif mtype == "transfer_master" and is_master:
                        # Hand the wheelmaster role to another member in the lobby.
                        target = data.get("pid")
                        if (isinstance(target, str) and target != pid
                                and target in room["conns"]):
                            room["master"] = target
                        else:
                            changed = False
                    elif mtype == "set_theme" and is_master:
                        theme = data.get("theme")
                        changed = theme in self.WHEEL_THEMES and theme != room["theme"]
                        if changed:
                            room["theme"] = theme
                    elif mtype == "spin" and is_master:
                        n = len(room["items"])
                        if n >= 2:
                            target = secrets.randbelow(n)
                            self._wheel_item_seq += 1
                            room["spin"] = {
                                "nonce": self._wheel_item_seq, "target": target,
                                "label": room["items"][target]["label"],
                                "count": n, "duration_ms": self.WHEEL_SPIN_MS,
                            }
                        else:
                            changed = False
                    else:
                        changed = False
                    if changed:
                        await self._wheel_broadcast()
        except Exception:
            logger.exception("Wheel WS error")
        finally:
            if pid is not None:
                async with self.wheel_lock:
                    room = self.wheel_room
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        room["conns"].pop(pid, None)
                        # Drop this player's pending proposals.
                        room["proposals"] = [p for p in room["proposals"] if p["by_pid"] != pid]
                        if room["conns"]:
                            # If the departing player was the wheelmaster, hand the
                            # role to the longest-present remaining member so the
                            # wheel survives the host leaving (explicit leave OR drop).
                            if room["master"] == pid or room["master"] not in room["conns"]:
                                room["master"] = self._wheel_next_master(room)
                            await self._wheel_broadcast()
                        else:
                            self.wheel_room = None
        return ws

    async def handle_derby_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            async with self.derby_lock:
                if self.derby_room is None:
                    self.derby_room = {"phase": "betting", "bets": {}, "conns": {},
                                       "race_no": 1, "last_race": None}
                room = self.derby_room
                # Reconnect: rebind this uid's existing watcher seat so a
                # dropped player keeps their pid (and any bet keyed to it)
                # instead of becoming a second watcher.
                existing = await self._mp_reconnect(room["conns"], uid, ws)
                if existing is not None:
                    pid = existing
                else:
                    self._derby_seat_seq += 1
                    pid = f"db{self._derby_seat_seq}"
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                await self._derby_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.derby_lock:
                    room = self.derby_room
                    if room is None:
                        break
                    if mtype == "bet" and room["phase"] == "betting":
                        try:
                            horse = int(data.get("horse", 0))
                            amount = int(data.get("amount", 0))
                        except (TypeError, ValueError):
                            horse, amount = 0, 0
                        if pid in room["bets"]:
                            await ws.send_json({"type": "error", "error": "You already bet this race."})
                        elif horse not in horserace_game.HORSES_BY_ID or amount <= 0:
                            await ws.send_json({"type": "error", "error": "Pick a horse and a positive amount."})
                        else:
                            d = await lb.server_leaderboard.modify_currency(uid, -amount, allow_negative=False)
                            if not d.get("success"):
                                await ws.send_json({"type": "error", "error": "Insufficient funds."})
                            else:
                                room["bets"][pid] = {"uid": uid, "name": name, "horse": horse, "amount": amount}
                    elif mtype == "race" and room["phase"] == "betting":
                        if len(room["bets"]) < 2:
                            await ws.send_json({"type": "error", "error": "Need at least 2 bettors for a derby."})
                        else:
                            await self._derby_run()
                    elif mtype == "again" and room["phase"] == "results":
                        room["phase"] = "betting"
                    elif mtype == "leave":
                        break
                    await self._derby_broadcast()
        except Exception:
            logger.exception("Derby WS error")
        finally:
            if pid is not None:
                async with self.derby_lock:
                    room = self.derby_room
                    # Skip teardown if a reconnect has taken over this seat
                    # (don't refund/drop the bet the reconnect now owns).
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        bet = room["bets"].pop(pid, None)
                        if bet is not None and room["phase"] == "betting":
                            try:
                                await lb.server_leaderboard.modify_currency(bet["uid"], bet["amount"])
                            except Exception:
                                logger.exception("Derby bet refund failed")
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._derby_broadcast()
                        else:
                            self.derby_room = None
        return ws

    # ── Pet Tournament (single-elim bracket, entry pool, spectated) ─────
    def _pt_broadcast_state(self, pid: str) -> dict:
        room = self.pt_room
        st = {
            "you": pid,
            "phase": room["phase"],  # lobby | running | done
            "entry": room["entry"],
            "pot": room["entry"] * len(room["entrants"]),
            "entrants": [{"pid": e["pid"], "name": e["name"],
                          "pet": {"name": e["pet"]["name"], "emoji": e["pet"].get("emoji", "🐾"),
                                  "level": e["pet"].get("level", 1)}}
                         for e in room["entrants"]],
            "can_start": room["phase"] == "lobby" and 2 <= len(room["entrants"]) <= 8,
            "bracket": [
                [{"a": m["a"] and {"pid": m["a"]["pid"], "name": m["a"]["name"],
                                   "pet_name": m["a"]["pet"]["name"], "emoji": m["a"]["pet"].get("emoji", "🐾"),
                                   "level": m["a"]["pet"].get("level", 1)},
                  "b": m["b"] and {"pid": m["b"]["pid"], "name": m["b"]["name"],
                                   "pet_name": m["b"]["pet"]["name"], "emoji": m["b"]["pet"].get("emoji", "🐾"),
                                   "level": m["b"]["pet"].get("level", 1)},
                  "winner": m["winner"], "bye": m["b"] is None}
                 for m in rnd]
                for rnd in room["bracket"]
            ],
            "last_match": room["last_match"],   # includes the battle log for the scene
            "champion": room["champion"] and {"pid": room["champion"]["pid"], "name": room["champion"]["name"],
                                              "pet_name": room["champion"]["pet"]["name"]},
            "your_settle": room["settle_info"].get(pid),
        }
        return st

    async def _pt_broadcast(self) -> None:
        room = self.pt_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                await conn["ws"].send_json(self._pt_broadcast_state(pid))
            except Exception:
                pass

    @staticmethod
    def _pt_pair_round(competitors: list, rng) -> list:
        """Pair a round; odd one out gets a bye (auto-advances)."""
        matches = []
        pool = competitors[:]
        while pool:
            a = pool.pop(0)
            b = pool.pop(0) if pool else None
            matches.append({"a": a, "b": b, "winner": a["pid"] if b is None else None, "log": None})
        return matches

    def _pt_back_to_lobby(self) -> dict:
        """Reset a finished bracket to the lobby, keeping connected entrants
        (unpaid — they pay the entry fee again at the next start)."""
        room = self.pt_room
        if not room:
            return {"ok": False, "error": "No tournament."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the tournament first."}
        entrants = []
        for e in room["entrants"]:
            if e["pid"] in room["conns"]:
                e2 = dict(e)
                e2["paid"] = False
                entrants.append(e2)
        room["entrants"] = entrants
        room["phase"] = "lobby"
        room["bracket"] = []
        room["last_match"] = None
        room["champion"] = None
        room["runner_up"] = None
        room["settled"] = False
        room["settle_info"] = {}
        return {"ok": True}

    async def _pt_settle(self) -> None:
        """Champion 70% / runner-up 30% (2 entrants: winner takes all). The pot
        is the players' own entries (PvP) — settled raw."""
        room = self.pt_room
        if not room or room["settled"] or room["champion"] is None:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        n = len(room["entrants"])
        pot = room["entry"] * n
        champ = room["champion"]
        runner = room["runner_up"]
        shares: dict[str, int] = {}
        if n == 2 or runner is None:
            shares[champ["pid"]] = pot
        else:
            shares[champ["pid"]] = pot * 7 // 10
            shares[runner["pid"]] = pot - shares[champ["pid"]]
        for e in room["entrants"]:
            share = shares.get(e["pid"], 0)
            net = share - room["entry"]
            won = e["pid"] == champ["pid"]
            try:
                if share > 0:
                    credit = await lb.server_leaderboard.modify_currency(e["uid"], share)
                    bal_before, bal_after = credit["previous_balance"], credit["new_balance"]
                else:
                    stats = await lb.server_leaderboard.get_user_stats(e["uid"])
                    bal_before = bal_after = stats.get("currency", 0)
                audit = await lb._record_audited_transaction(
                    user_id=e["uid"], user_identity={"username": e["name"]},
                    game_key="pettourney", amount_delta=net,
                    balance_before=bal_before, balance_after=bal_after,
                    outcome="champion" if won else ("runner_up" if e["pid"] == (runner or {}).get("pid") else "loss"),
                )
                await lb.server_leaderboard.record_game_result(e["uid"], "pettourney", won)
                room["settle_info"][e["pid"]] = {"net": net, "share": share,
                                                 "audit_id": audit.get("audit_id")}
            except Exception:
                logger.exception("Pet tournament settle failed (uid=%s)", e.get("uid"))

    async def handle_pettourney_ws(self, request: web.Request) -> web.WebSocketResponse:
        import copy as _copy
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        pc = self.bot.get_cog("Pets")
        if lb is None or pc is None:
            await ws.send_json({"type": "error", "error": "Pets/economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                entry = int(first.get("entry", 0))
            except (TypeError, ValueError):
                entry = 0
            if entry <= 0:
                await ws.send_json({"type": "error", "error": "entry fee must be positive"})
                await ws.close()
                return ws

            async with self.pt_lock:
                room = self.pt_room
                # Reconnect: rebind this uid's existing entrant instead of
                # paying the entry fee again / being locked out by the
                # underway guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._pt_broadcast()
                else:
                    if room is not None and room["phase"] != "lobby":
                        await ws.send_json({"type": "error", "error": "A tournament is already underway."})
                        await ws.close()
                        return ws
                    if room is not None:
                        entry = room["entry"]  # later joiners inherit the entry fee
                    if room is not None and len(room["entrants"]) >= 8:
                        await ws.send_json({"type": "error", "error": "Bracket is full (8)."})
                        await ws.close()
                        return ws
                    ud = pc._get_user_data(uid)
                    active = pc._get_active_pet(ud)
                    if not active:
                        await ws.send_json({"type": "error", "error": "No active pet — adopt/select one with the bot first."})
                        await ws.close()
                        return ws
                    d = await lb.server_leaderboard.modify_currency(uid, -entry, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the entry fee."})
                        await ws.close()
                        return ws
                    self._pt_seat_seq += 1
                    pid = f"pt{self._pt_seat_seq}"
                    if room is None:
                        room = {"phase": "lobby", "entry": entry, "entrants": [], "conns": {},
                                "bracket": [], "last_match": None, "champion": None,
                                "runner_up": None, "settled": False, "settle_info": {}}
                        self.pt_room = room
                    # Tournament pets are frozen snapshots — no XP/W-L mutation.
                    room["entrants"].append({"pid": pid, "uid": uid, "name": name,
                                             "pet": _copy.deepcopy(active), "paid": True})
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    await self._pt_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.pt_lock:
                    room = self.pt_room
                    if room is None:
                        break
                    if mtype == "back_to_lobby":
                        rb = self._pt_back_to_lobby()
                        if not rb.get("ok"):
                            await ws.send_json({"type": "error", "error": rb["error"]})
                    elif mtype == "start" and room["phase"] == "lobby":
                        if len(room["entrants"]) < 2:
                            await ws.send_json({"type": "error", "error": "Need at least 2 pets."})
                        else:
                            buy = await self._mp_charge_unpaid(room["entrants"], room["entry"])
                            if not buy.get("ok"):
                                await ws.send_json({"type": "error", "error": buy["error"]})
                            else:
                                order = room["entrants"][:]
                                random.shuffle(order)
                                room["bracket"] = [self._pt_pair_round(order, random)]
                                room["phase"] = "running"
                    elif mtype == "next_match" and room["phase"] == "running":
                        rnd = room["bracket"][-1]
                        match = next((m for m in rnd if m["winner"] is None), None)
                        if match is not None:
                            res = pet_simulate(match["a"]["pet"], match["b"]["pet"])
                            win = match["a"] if res["winner"] == "a" else match["b"]
                            match["winner"] = win["pid"]
                            match["log"] = res["log"]
                            room["last_match"] = {
                                "a": {"name": match["a"]["name"], "pet_name": res["a_name"],
                                      "emoji": res["a_emoji"], "level": match["a"]["pet"].get("level", 1)},
                                "b": {"name": match["b"]["name"], "pet_name": res["b_name"],
                                      "emoji": res["b_emoji"], "level": match["b"]["pet"].get("level", 1)},
                                "winner_pid": win["pid"], "log": res["log"],
                                "round_no": len(room["bracket"]),
                            }
                        if all(m["winner"] is not None for m in rnd):
                            winners = [(m["a"] if m["winner"] == m["a"]["pid"] else m["b"]) for m in rnd]
                            if len(winners) == 1:
                                room["champion"] = winners[0]
                                final = rnd[-1]
                                if final["b"] is not None:
                                    loser = final["a"] if final["winner"] == final["b"]["pid"] else final["b"]
                                    room["runner_up"] = loser
                                room["phase"] = "done"
                                await self._pt_settle()
                            else:
                                room["bracket"].append(self._pt_pair_round(winners, random))
                    elif mtype == "leave":
                        break
                    await self._pt_broadcast()
        except Exception:
            logger.exception("Pet tournament WS error")
        finally:
            if pid is not None:
                async with self.pt_lock:
                    room = self.pt_room
                    # Skip teardown if a reconnect has taken over this entrant.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        if room["phase"] == "lobby":
                            seat = next((e for e in room["entrants"] if e["pid"] == pid), None)
                            if seat is not None:
                                try:
                                    await lb.server_leaderboard.modify_currency(seat["uid"], room["entry"])
                                except Exception:
                                    logger.exception("Pet tournament refund failed")
                                room["entrants"].remove(seat)
                        # Mid-tournament: the snapshot pet plays on; the player
                        # keeps prize rights (paid to their account at settle).
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._pt_broadcast()
                        elif room["phase"] != "running":
                            self.pt_room = None
        return ws

    # ── Liar's Dice (2-8, ante pot, last dice standing) ──────────────────
    async def _ld_broadcast(self) -> None:
        room = self.ld_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                if room["game"] is None:
                    st = {"phase": "lobby", "you": pid,
                          "players": [{"pid": p, "name": s["name"]} for p, s in room["seats"].items()],
                          "can_start": len(room["seats"]) >= 2,
                          "ones_wild": room.get("ones_wild", True),
                          "host_pid": next(iter(room["seats"]), None)}
                else:
                    st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                st["turn_deadline"] = room.get("turn_deadline")
                st.setdefault("ones_wild", room.get("ones_wild", True))
                await conn["ws"].send_json(st)
            except Exception:
                pass

    async def _ld_schedule_turn_timer(self) -> None:
        """Cancel any existing turn watchdog and spawn a fresh one for the current turn holder."""
        import time as _time
        room = self.ld_room
        if not room or not room.get("game"):
            return
        game = room["game"]
        if game.phase != "bidding" or not game.turn:
            room["turn_deadline"] = None
            return
        from utils.liars_dice import TURN_TIMEOUT
        deadline = _time.time() + TURN_TIMEOUT
        room["turn_deadline"] = deadline
        old = room.get("turn_task")
        if old and not old.done():
            old.cancel()
        turn_pid = game.turn
        task = asyncio.create_task(self._ld_turn_timer_task(turn_pid, deadline))
        room["turn_task"] = task

    async def _ld_turn_timer_task(self, turn_pid: str, deadline: float) -> None:
        import time as _time
        sleep_secs = max(0.0, deadline - _time.time())
        await asyncio.sleep(sleep_secs)
        async with self.ld_lock:
            room = self.ld_room
            if not room or not room.get("game"):
                return
            game = room["game"]
            if game.phase != "bidding" or game.turn != turn_pid:
                return  # turn already advanced — nothing to do
            qty, face = game.min_raise()
            res = game.bid(turn_pid, qty, face)
            if not res.get("ok"):
                # No legal raise (the bid is already at the ceiling, e.g.
                # all dice at face 6 in non-wild mode) — auto-call instead so
                # the round resolves rather than stalling on this player.
                game.call(turn_pid)
                room["turn_deadline"] = None
            await self._ld_settle()
            # Only re-arm the timer if we're still mid-bidding (an auto-call
            # ends the round → reveal/gameover, no next turn to time).
            if game.phase == "bidding":
                await self._ld_schedule_turn_timer()
        await self._ld_broadcast()

    def _ld_back_to_lobby(self) -> dict:
        """Reset a finished game to the lobby, keeping everyone still connected
        seated (unpaid — they buy in again at the next start)."""
        room = self.ld_room
        if not room or room["game"] is None:
            return {"ok": False, "error": "No game."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the game first."}
        old = room.get("turn_task")
        if old and not old.done():
            old.cancel()
        room["turn_task"] = None
        room["turn_deadline"] = None
        new_seats = {}
        for cpid, conn in room["conns"].items():
            new_seats[cpid] = {"uid": conn["uid"], "name": conn["name"], "paid": False}
        room["game"] = None
        room["seats"] = new_seats
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        return {"ok": True}

    async def _ld_settle(self) -> None:
        """Last player with dice takes the whole ante pot (PvP — raw)."""
        room = self.ld_room
        game = room and room.get("game")
        if not room or room["settled"] or not game:
            return
        res = game.result()
        if not res:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        for p, seat in room["seats"].items():
            uid = seat["uid"]
            if uid in room["forfeited"]:
                continue  # audited when they bailed
            won = res["winner_uid"] == uid
            try:
                if won:
                    credit = await lb.server_leaderboard.modify_currency(uid, room["pot"])
                    net = room["pot"] - room["stake"]
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="liarsdice", amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="win",
                    )
                    room["settle_info"][p] = {"net": net, "outcome": "win",
                                              "audit_id": audit.get("audit_id")}
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="liarsdice", amount_delta=-room["stake"],
                        balance_before=bal, balance_after=bal, outcome="loss",
                    )
                    room["settle_info"][p] = {"net": -room["stake"], "outcome": "loss",
                                              "audit_id": audit.get("audit_id")}
                await lb.server_leaderboard.record_game_result(uid, "liarsdice", won)
            except Exception:
                logger.exception("Liar's dice settle failed (uid=%s)", uid)

    async def handle_liarsdice_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.ld_lock:
                room = self.ld_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # again / being locked out by the in-progress guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._ld_broadcast()
                else:
                    if room is not None and room["game"] is not None:
                        await ws.send_json({"type": "error", "error": "A game is already underway."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    if room is not None and len(room["seats"]) >= 8:
                        await ws.send_json({"type": "error", "error": "Table is full (8)."})
                        await ws.close()
                        return ws
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._ld_seat_seq += 1
                    pid = f"ld{self._ld_seat_seq}"
                    if room is None:
                        room = {"game": None, "stake": stake, "pot": 0, "conns": {}, "seats": {},
                                "settled": False, "settle_info": {}, "forfeited": set(),
                                "ones_wild": True, "turn_deadline": None, "turn_task": None}
                        self.ld_room = room
                    room["seats"][pid] = {"uid": uid, "name": name, "paid": True}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    await self._ld_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.ld_lock:
                    room = self.ld_room
                    if room is None:
                        break
                    res = {"ok": True}
                    host_pid = next(iter(room["seats"]), None)
                    if mtype == "set_ones_wild" and room["game"] is None:
                        if pid != host_pid:
                            res = {"ok": False, "error": "Only the host can change this setting."}
                        else:
                            room["ones_wild"] = bool(data.get("value", True))
                    elif mtype == "back_to_lobby" and room["game"] is not None:
                        res = self._ld_back_to_lobby()
                    elif mtype == "start" and room["game"] is None:
                        if len(room["seats"]) < 2:
                            res = {"ok": False, "error": "Need at least 2 players."}
                        else:
                            res = await self._party_collect_buyins(room)
                        if res.get("ok"):
                            game = LiarsDiceTable(ones_wild=room.get("ones_wild", True))
                            for spid, seat in room["seats"].items():
                                game.seat(spid, seat["name"], seat["uid"])
                            game.start_game()
                            room["game"] = game
                            await self._ld_schedule_turn_timer()
                    elif room["game"] is not None:
                        game = room["game"]
                        if mtype == "bid":
                            res = game.bid(pid, int(data.get("quantity", 0)), int(data.get("face", 0)))
                            if res.get("ok"):
                                await self._ld_schedule_turn_timer()
                        elif mtype == "call":
                            res = game.call(pid)
                            if res.get("ok"):
                                # Reveal phase — cancel turn timer
                                old = room.get("turn_task")
                                if old and not old.done():
                                    old.cancel()
                                room["turn_deadline"] = None
                        elif mtype == "next_round":
                            res = game.next_round()
                            if res.get("ok"):
                                await self._ld_schedule_turn_timer()
                        elif mtype == "leave":
                            break
                        if res.get("ok"):
                            await self._ld_settle()
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid move")})
                        except Exception:
                            pass
                    await self._ld_broadcast()
        except Exception:
            logger.exception("Liar's dice WS error")
        finally:
            if pid is not None:
                async with self.ld_lock:
                    room = self.ld_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        seat = room["seats"].get(pid)
                        # Cancel the turn timer when anyone leaves
                        old_task = room.get("turn_task")
                        if old_task and not old_task.done():
                            old_task.cancel()
                        if room["game"] is None and not room["settled"]:
                            # Lobby leave — refund only a seat that actually paid
                            # (after a return-to-lobby reset seats are unpaid).
                            if seat is not None:
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Liar's dice lobby refund failed")
                                    room["pot"] -= room["stake"]
                                room["seats"].pop(pid, None)
                        elif room["game"] is not None and not room["settled"] and seat is not None:
                            # Mid-game bail: dice leave the table, stake stays
                            # in the pot — audited as a loss right now.
                            if seat["uid"] not in room["forfeited"]:
                                room["forfeited"].add(seat["uid"])
                                try:
                                    stats = await lb.server_leaderboard.get_user_stats(seat["uid"])
                                    bal = stats.get("currency", 0)
                                    await lb._record_audited_transaction(
                                        user_id=seat["uid"], user_identity={"username": seat["name"]},
                                        game_key="liarsdice", amount_delta=-room["stake"],
                                        balance_before=bal, balance_after=bal, outcome="forfeit",
                                    )
                                    await lb.server_leaderboard.record_game_result(seat["uid"], "liarsdice", False)
                                except Exception:
                                    logger.exception("Liar's dice forfeit audit failed")
                            room["game"].remove(pid)
                            await self._ld_settle()
                            if room["game"].phase == "bidding":
                                await self._ld_schedule_turn_timer()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._ld_broadcast()
                        else:
                            self.ld_room = None
        return ws

    # ── Battleship (1v1 stake duel) ──────────────────────────────────────
    async def _bs_broadcast(self) -> None:
        room = self.bs_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                if room["game"] is None:
                    st = {"phase": "waiting", "you": pid,
                          "players": [s["name"] for s in room["seats"].values()]}
                else:
                    st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    async def _bs_play_again(self) -> dict:
        """Rematch the same two players with a fresh board (new stakes)."""
        def make_game(seats):
            g = BattleshipGame()
            for spid, seat in seats.items():
                g.seat(spid, seat["name"], seat["uid"])
            return g
        return await self._mp_rematch_2p(self.bs_room, make_game)

    async def _bs_settle(self) -> None:
        """Winner takes the 2x-stake pot (PvP — raw)."""
        room = self.bs_room
        game = room and room.get("game")
        if not room or room["settled"] or not game:
            return
        res = game.result()
        if not res:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        for p, seat in room["seats"].items():
            uid = seat["uid"]
            won = res["winner_uid"] == uid
            try:
                if won:
                    credit = await lb.server_leaderboard.modify_currency(uid, room["pot"])
                    net = room["pot"] - room["stake"]
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="battleship", amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="win",
                    )
                    room["settle_info"][p] = {"net": net, "outcome": "win",
                                              "audit_id": audit.get("audit_id")}
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="battleship", amount_delta=-room["stake"],
                        balance_before=bal, balance_after=bal, outcome="loss",
                    )
                    room["settle_info"][p] = {"net": -room["stake"], "outcome": "loss",
                                              "audit_id": audit.get("audit_id")}
                await lb.server_leaderboard.record_game_result(uid, "battleship", won)
            except Exception:
                logger.exception("Battleship settle failed (uid=%s)", uid)

    async def handle_battleship_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.bs_lock:
                room = self.bs_room
                # Reconnect: rebind this uid's seat instead of being blocked by
                # the busy-guard (which would otherwise lock a dropped player
                # out and orphan their stake in the running match).
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._bs_broadcast()
                else:
                    if room is not None and (len(room["conns"]) >= 2 or room["settled"]):
                        await ws.send_json({"type": "error", "error": "Table is busy — try again shortly."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._bs_seat_seq += 1
                    pid = f"bs{self._bs_seat_seq}"
                    if room is None:
                        room = {"game": None, "stake": stake, "pot": 0, "conns": {}, "seats": {},
                                "settled": False, "settle_info": {}}
                        self.bs_room = room
                    room["seats"][pid] = {"uid": uid, "name": name}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    if len(room["conns"]) == 2:
                        game = BattleshipGame()
                        for spid, seat in room["seats"].items():
                            game.seat(spid, seat["name"], seat["uid"])
                        room["game"] = game
                    await self._bs_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.bs_lock:
                    room = self.bs_room
                    if room is None or room["game"] is None:
                        if mtype == "leave":
                            break
                        continue
                    game = room["game"]
                    res = {"ok": True}
                    if mtype == "play_again":
                        res = await self._bs_play_again()
                    elif mtype == "place":
                        res = game.place_ships(pid, data.get("ships") or [])
                    elif mtype == "autoplace":
                        res = game.auto_place(pid)
                    elif mtype == "fire":
                        res = game.fire(pid, int(data.get("row", -1)), int(data.get("col", -1)))
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid move")})
                        except Exception:
                            pass
                    else:
                        await self._bs_settle()
                    await self._bs_broadcast()
        except Exception:
            logger.exception("Battleship WS error")
        finally:
            if pid is not None:
                async with self.bs_lock:
                    room = self.bs_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        if not room["settled"]:
                            if room["game"] is None:
                                seat = room["seats"].get(pid)
                                if seat is not None:
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Battleship waiting refund failed")
                                    room["settled"] = True
                            else:
                                room["game"].remove(pid)
                                await self._bs_settle()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._bs_broadcast()
                        else:
                            self.bs_room = None
        return ws

    # ── shared helpers for the ante-pot party rooms ──────────────────────
    async def _party_settle_shares(self, room: dict, game_key: str,
                                   shares: dict[int, int], won_uids: set[int]) -> None:
        """Pay each non-forfeited seat its pot share (0 = stake lost), audit
        and record stats. These pots are the players' own antes (PvP) —
        settled raw, no buff multiplier."""
        lb = self.lb
        if lb is None:
            return
        for p, seat in room["seats"].items():
            uid = seat["uid"]
            if uid in room["forfeited"]:
                continue  # audited when they bailed
            share = int(shares.get(uid, 0))
            net = share - room["stake"]
            won = uid in won_uids
            try:
                if share > 0:
                    credit = await lb.server_leaderboard.modify_currency(uid, share)
                    bal_before, bal_after = credit["previous_balance"], credit["new_balance"]
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal_before = bal_after = stats.get("currency", 0)
                outcome = "win" if won else ("push" if net == 0 else "loss")
                audit = await lb._record_audited_transaction(
                    user_id=uid, user_identity={"username": seat["name"]},
                    game_key=game_key, amount_delta=net,
                    balance_before=bal_before, balance_after=bal_after, outcome=outcome,
                )
                await lb.server_leaderboard.record_game_result(uid, game_key, won)
                room["settle_info"][p] = {"net": net, "share": share, "outcome": outcome,
                                          "audit_id": audit.get("audit_id")}
            except Exception:
                logger.exception("%s settle failed (uid=%s)", game_key, uid)

    async def _party_forfeit(self, room: dict, game_key: str, seat: dict) -> None:
        """Audit a mid-game leaver's lost stake immediately (pot keeps it)."""
        lb = self.lb
        if lb is None or seat["uid"] in room["forfeited"]:
            return
        room["forfeited"].add(seat["uid"])
        try:
            stats = await lb.server_leaderboard.get_user_stats(seat["uid"])
            bal = stats.get("currency", 0)
            await lb._record_audited_transaction(
                user_id=seat["uid"], user_identity={"username": seat["name"]},
                game_key=game_key, amount_delta=-room["stake"],
                balance_before=bal, balance_after=bal, outcome="forfeit",
            )
            await lb.server_leaderboard.record_game_result(seat["uid"], game_key, False)
        except Exception:
            logger.exception("%s forfeit audit failed", game_key)

    @staticmethod
    def _split_even(pot: int, uids: list[int], remainder_to: int | None = None) -> dict[int, int]:
        """Even integer split; leftover Bucks go to `remainder_to` (or the first uid)."""
        if not uids:
            return {}
        each = pot // len(uids)
        shares = {u: each for u in uids}
        left = pot - each * len(uids)
        shares[remainder_to if remainder_to in shares else uids[0]] += left
        return shares

    # ── Imposter (Spyfall-style, 3-8, winner(s) take the ante pot) ──────
    async def _imp_broadcast(self) -> None:
        room = self.imp_room
        if not room:
            return
        specs = room.get("spectators") or {}
        names = [s["name"] for s in specs.values()]
        avatars = self._avatars_for(s["uid"] for s in room["seats"].values())
        for pid, conn in list(room["conns"].items()):
            try:
                st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                st["spectators"] = names
                st["avatars"] = avatars
                await conn["ws"].send_json(st)
            except Exception:
                pass
        await self._spectate_broadcast(specs, room["game"],
                                       extra={"stake": room["stake"], "pot": room["pot"], "avatars": avatars})

    async def _imp_settle(self) -> None:
        room = self.imp_room
        game = room and room.get("game")
        if not room or room["settled"] or not game:
            return
        res = game.result()
        st = game.state_for(next(iter(room["seats"]), ""))
        if res is None and st.get("state") != "waiting":
            return  # round still running
        room["settled"] = True
        pot = room["pot"]
        if res is None:
            # Aborted round (too few players) — refund the survivors.
            shares = {s["uid"]: room["stake"] for s in room["seats"].values()}
            await self._party_settle_shares(room, "imposter", shares, set())
            return
        if res["outcome"] == "imposter_win":
            shares = {res["imposter_uid"]: pot}
            won = {res["imposter_uid"]}
        else:
            crew = [u for u in res["crew_uids"] if u not in room["forfeited"]]
            caller_pid = res.get("vote_caller")
            caller_uid = room["seats"].get(caller_pid, {}).get("uid") if caller_pid else None
            shares = self._split_even(pot, crew, remainder_to=caller_uid)
            won = set(crew)
        await self._party_settle_shares(room, "imposter", shares, won)

    def _imp_back_to_lobby(self) -> dict:
        """Reset a finished round to a fresh waiting lobby, keeping everyone
        still connected seated (unpaid — they buy in again at the next start)."""
        room = self.imp_room
        if not room:
            return {"ok": False, "error": "No game."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the round first."}
        game = ImposterTable()
        seats = {}
        for cpid, conn in room["conns"].items():
            game.seat(cpid, conn["name"], conn["uid"])
            seats[cpid] = {"uid": conn["uid"], "name": conn["name"], "paid": False}
        room["game"] = game
        room["seats"] = seats
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        return {"ok": True}

    async def handle_imposter_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            # ── Spectator: watch a live game (no seat, no ante, read-only) ──
            if first.get("spectate"):
                sid = None
                try:
                    async with self.imp_lock:
                        room = self.imp_room
                        if room is None:
                            await ws.send_json({"type": "error", "error": "No Imposter game to watch right now."})
                            await ws.close()
                            return ws
                        self._imp_seat_seq += 1
                        sid = f"impspec{self._imp_seat_seq}"
                        room.setdefault("spectators", {})[sid] = {"ws": ws, "name": name}
                        await self._imp_broadcast()
                    await self._spectator_wait(ws)
                finally:
                    if sid is not None:
                        async with self.imp_lock:
                            room = self.imp_room
                            if room is not None:
                                (room.get("spectators") or {}).pop(sid, None)
                                await self._imp_broadcast()
                return ws

            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.imp_lock:
                room = self.imp_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # again / being locked out by the in-progress guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._imp_broadcast()
                else:
                    in_round = room is not None and room["game"].state_for("")["state"] not in ("waiting",) \
                        and not room["settled"]
                    if room is not None and (in_round or room["settled"] or len(room["seats"]) >= 8):
                        await ws.send_json({"type": "error", "error": "Round in progress — try again shortly."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._imp_seat_seq += 1
                    pid = f"im{self._imp_seat_seq}"
                    if room is None:
                        room = {"game": ImposterTable(), "stake": stake, "pot": 0, "conns": {},
                                "seats": {}, "settled": False, "settle_info": {}, "forfeited": set()}
                        self.imp_room = room
                    room["game"].seat(pid, name, uid)
                    room["seats"][pid] = {"uid": uid, "name": name, "paid": True}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    await self._imp_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.imp_lock:
                    room = self.imp_room
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if mtype == "back_to_lobby":
                        res = self._imp_back_to_lobby()
                    elif mtype == "start":
                        # Validate BEFORE charging so a short/invalid lobby
                        # can't debit everyone for a start that won't happen.
                        res = await self._party_collect_buyins(
                            room,
                            validate=lambda: None if game.can_start()
                            else "Need 3-8 players and no active round.",
                        )
                        if res.get("ok"):
                            res = game.start_round()
                            if not isinstance(res, dict):
                                res = {"ok": bool(res)}
                    elif mtype == "call_vote":
                        res = game.call_vote(pid)
                    elif mtype == "vote":
                        res = game.vote(pid, str(data.get("target", "")))
                    elif mtype == "guess":
                        res = game.guess_location(pid, str(data.get("location", "")))
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    else:
                        await self._imp_settle()
                    await self._imp_broadcast()
        except Exception:
            logger.exception("Imposter WS error")
        finally:
            if pid is not None:
                async with self.imp_lock:
                    room = self.imp_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        seat = room["seats"].get(pid)
                        st = room["game"].state_for("")
                        # Economy handling (refund in lobby / forfeit mid-round)
                        # only applies while the pot is live.
                        settle_needed = False
                        if not room["settled"] and seat is not None:
                            if st["state"] == "waiting":
                                # Only refund a seat that actually paid — after a
                                # return-to-lobby reset seats are unpaid.
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Imposter lobby refund failed")
                                    room["pot"] -= room["stake"]
                                room["seats"].pop(pid, None)
                            else:
                                await self._party_forfeit(room, "imposter", seat)
                                settle_needed = True
                        # Always drop the leaver from the roster — even after the
                        # round has settled — so the player list never goes stale.
                        room["game"].remove(pid)
                        if settle_needed:
                            await self._imp_settle()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._imp_broadcast()
                        else:
                            # No players left — close spectators, drop the room.
                            for s in list((room.get("spectators") or {}).values()):
                                try:
                                    await s["ws"].close()
                                except Exception:
                                    pass
                            self.imp_room = None
        return ws

    # ── Codenames (two teams, ante pot to the winning team) ─────────────
    async def _cn_broadcast(self) -> None:
        room = self.cn_room
        if not room:
            return
        specs = room.get("spectators") or {}
        names = [s["name"] for s in specs.values()]
        deadline = room.get("clue_deadline") if room["game"].phase == "clue" else None
        for pid, conn in list(room["conns"].items()):
            try:
                st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                st["spectators"] = names
                st["clue_deadline"] = deadline
                await conn["ws"].send_json(st)
            except Exception:
                pass
        # Read-only neutral board for watchers (no team, no spymaster key).
        await self._spectate_broadcast(specs, room["game"],
                                       extra={"stake": room["stake"], "pot": room["pot"],
                                              "clue_deadline": deadline})

    def _cn_cancel_clue_timer(self, room: dict) -> None:
        task = room.get("clue_task")
        if task is not None and not task.done():
            task.cancel()
        room["clue_task"] = None

    def _cn_arm_clue_timer(self) -> None:
        """Arm/refresh the spymaster clue timer to match the current phase. Idempotent
        within a clue phase (keyed on the engine's turn counter), so calling it after
        every action just re-arms on a fresh turn and cancels once we leave 'clue'.
        (cn_lock held by the caller.)"""
        room = self.cn_room
        if not room:
            return
        game = room["game"]
        if game.phase == "clue" and not room["settled"]:
            turn_key = game.turns_started
            task = room.get("clue_task")
            if room.get("clue_turn") == turn_key and task is not None and not task.done():
                return  # already counting down for this turn
            self._cn_cancel_clue_timer(room)
            room["clue_turn"] = turn_key
            room["clue_deadline"] = time.time() + CODENAMES_CLUE_SECONDS
            try:
                room["clue_task"] = asyncio.get_running_loop().create_task(
                    self._cn_clue_timeout(turn_key))
            except RuntimeError:
                room["clue_task"] = None  # no loop (sync tests)
        else:
            self._cn_cancel_clue_timer(room)
            room["clue_deadline"] = None
            room["clue_turn"] = None

    async def _cn_clue_timeout(self, turn_key: int) -> None:
        try:
            await asyncio.sleep(CODENAMES_CLUE_SECONDS)
        except asyncio.CancelledError:
            return
        async with self.cn_lock:
            room = self.cn_room
            if not room:
                return
            game = room["game"]
            # Only act if we're still on the same untouched clue phase.
            if game.phase == "clue" and game.turns_started == turn_key and not room["settled"]:
                if game.skip_clue():
                    self._cn_arm_clue_timer()  # start the next team's clock
                    await self._cn_broadcast()

    async def _cn_settle(self, *, aborted: bool = False) -> None:
        room = self.cn_room
        game = room and room.get("game")
        if not room or room["settled"] or not game:
            return
        res = game.result()
        if res is None and not aborted:
            return
        room["settled"] = True
        if res is None:
            # Aborted — refund everyone still seated.
            shares = {s["uid"]: room["stake"] for s in room["seats"].values()}
            await self._party_settle_shares(room, "codenames", shares, set())
            return
        winners = [u for u in res["winner_uids"] if u not in room["forfeited"]]
        shares = self._split_even(room["pot"], winners)
        await self._party_settle_shares(room, "codenames", shares, set(winners))

    async def _cn_back_to_lobby(self) -> dict:
        """Reset a finished game to a fresh setup lobby, keeping everyone still
        connected seated (unpaid — they buy in again at the next start)."""
        room = self.cn_room
        if not room or not room.get("game"):
            return {"ok": False, "error": "No game."}
        if room["game"].state_for("")["phase"] != "gameover":
            return {"ok": False, "error": "Finish the game first."}
        game = CodenamesTable()
        seats = {}
        for cpid, conn in room["conns"].items():
            game.seat(cpid, conn["name"], conn["uid"])
            seats[cpid] = {"uid": conn["uid"], "name": conn["name"], "paid": False}
        room["game"] = game
        room["seats"] = seats
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        self._cn_cancel_clue_timer(room)
        room["clue_deadline"] = None
        room["clue_turn"] = None
        return {"ok": True}

    async def _cn_collect_buyins(self) -> dict:
        """Collect the stake from any seat that returned to the lobby unpaid,
        validating team setup first (so we never charge for a start that the
        engine would reject)."""
        room = self.cn_room
        if not room:
            return {"ok": False, "error": "Unavailable."}
        res = await self._mp_charge_unpaid(
            room["seats"].values(), room["stake"],
            validate=room["game"]._validate_setup,
        )
        if res.get("ok"):
            room["pot"] += room["stake"] * res["charged"]
        return res

    async def handle_codenames_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            # ── Spectator: watch a live game (no seat, no stake, read-only) ──
            if first.get("spectate"):
                sid = None
                try:
                    async with self.cn_lock:
                        room = self.cn_room
                        if room is None:
                            await ws.send_json({"type": "error", "error": "No Codenames game to watch right now."})
                            await ws.close()
                            return ws
                        self._cn_seat_seq += 1
                        sid = f"cnspec{self._cn_seat_seq}"
                        room.setdefault("spectators", {})[sid] = {"ws": ws, "name": name}
                        await self._cn_broadcast()
                    await self._spectator_wait(ws)
                finally:
                    if sid is not None:
                        async with self.cn_lock:
                            room = self.cn_room
                            if room is not None:
                                (room.get("spectators") or {}).pop(sid, None)
                                await self._cn_broadcast()
                return ws

            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.cn_lock:
                room = self.cn_room
                # Reconnect: rebind this uid's existing seat (even mid-game)
                # before the in-progress guard, so a dropped player can return
                # without paying the stake again or being locked out.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    self._cn_arm_clue_timer()  # ensure a live clock if they dropped mid-clue
                    await self._cn_broadcast()
                else:
                    if room is not None and (room["game"].state_for("")["phase"] != "setup"
                                             or room["settled"] or len(room["seats"]) >= 8):
                        await ws.send_json({"type": "error", "error": "Game in progress — try again shortly."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._cn_seat_seq += 1
                    pid = f"cn{self._cn_seat_seq}"
                    if room is None:
                        room = {"game": CodenamesTable(), "stake": stake, "pot": 0, "conns": {},
                                "seats": {}, "settled": False, "settle_info": {}, "forfeited": set(),
                                "spectators": {}, "clue_deadline": None, "clue_task": None,
                                "clue_turn": None}
                        self.cn_room = room
                    room["game"].seat(pid, name, uid)
                    # paid=True: stake was just collected at join. After a
                    # "back to lobby" reset, kept seats are marked unpaid and
                    # re-collected at the next start.
                    room["seats"][pid] = {"uid": uid, "name": name, "paid": True}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    await self._cn_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.cn_lock:
                    room = self.cn_room
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if mtype == "set_team":
                        res = game.set_team(pid, str(data.get("team", "")))
                    elif mtype == "set_spymaster":
                        res = game.set_spymaster(pid)
                    elif mtype == "auto_teams":
                        res = game.auto_teams()
                    elif mtype == "back_to_lobby":
                        res = await self._cn_back_to_lobby()
                    elif mtype == "start":
                        # Collect the stake from any seat that returned to the
                        # lobby unpaid, then start. Validate first so we never
                        # charge for a start that can't happen.
                        res = await self._cn_collect_buyins()
                        if res.get("ok"):
                            res = game.start_game()
                    elif mtype == "clue":
                        res = game.give_clue(pid, str(data.get("word", "")), int(data.get("number", 0)))
                    elif mtype == "guess":
                        res = game.guess(pid, int(data.get("index", -1)))
                    elif mtype == "pass":
                        res = game.pass_turn(pid)
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    else:
                        await self._cn_settle()
                    self._cn_arm_clue_timer()  # match the timer to the new phase
                    await self._cn_broadcast()
        except Exception:
            logger.exception("Codenames WS error")
        finally:
            if pid is not None:
                async with self.cn_lock:
                    room = self.cn_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        seat = room["seats"].get(pid)
                        phase = room["game"].state_for("")["phase"]
                        forfeit = False
                        if not room["settled"] and seat is not None:
                            if phase in ("setup", "gameover"):
                                if phase == "setup":
                                    # Refund only a seat that actually paid —
                                    # after a return-to-lobby reset seats are
                                    # unpaid until the next start.
                                    if seat.get("paid"):
                                        try:
                                            await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                        except Exception:
                                            logger.exception("Codenames lobby refund failed")
                                        room["pot"] -= room["stake"]
                                    room["seats"].pop(pid, None)
                            else:
                                await self._party_forfeit(room, "codenames", seat)
                                forfeit = True
                        # Always drop the leaver from the roster so it can't go stale.
                        room["game"].remove(pid)
                        if forfeit:
                            # A spymaster (or last guesser) leaving aborts the game.
                            # remove()/_abort() drives the table to "gameover" with
                            # no winner — refund everyone still seated.
                            post = room["game"].state_for("")["phase"]
                            await self._cn_settle(aborted=(post == "gameover"))
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            self._cn_arm_clue_timer()  # an abort moves to gameover → cancels
                            await self._cn_broadcast()
                        else:
                            self._cn_cancel_clue_timer(room)  # last player gone — kill the clock
                            self.cn_room = None
        return ws

    # ── Apologies (Sorry!-style race, ante pot to the winner) ───────────
    APOLOGIES_TURN_SECONDS = 45
    APOLOGIES_MIN_PLAYERS = 2
    APOLOGIES_MAX_PLAYERS = 4

    async def _ap_broadcast(self) -> None:
        room = self.ap_room
        if not room:
            return
        game = room["game"]
        host = next(iter(room["seats"]), None)
        can_start = (game.phase == "waiting"
                     and len(room["seats"]) >= self.APOLOGIES_MIN_PLAYERS)
        geometry = game.board_geometry()
        for pid, conn in list(room["conns"].items()):
            try:
                st = game.state_for(pid)
                st["type"] = "state"
                st["geometry"] = geometry
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["host_pid"] = host
                st["can_start"] = can_start
                st["min_players"] = self.APOLOGIES_MIN_PLAYERS
                st["max_players"] = self.APOLOGIES_MAX_PLAYERS
                st["turn_seconds"] = self.APOLOGIES_TURN_SECONDS
                st["turn_deadline"] = room.get("turn_deadline")
                st["settle"] = room["settle_info"].get(pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    # ── turn clock ──────────────────────────────────────────────────────
    def _ap_cancel_turn_timer(self, room: dict) -> None:
        task = room.get("turn_task")
        if task is not None and not task.done():
            task.cancel()
        room["turn_task"] = None

    @staticmethod
    def _ap_turn_key(game) -> str:
        """Identifies one player's turn. Deliberately keyed on turns_taken and
        NOT on the drawn card, so drawing doesn't buy a second full clock — a
        turn is draw+play on one deadline."""
        return f"{game.turn}:{game.turns_taken}"

    def _ap_arm_turn_timer(self) -> None:
        """Arm/refresh the turn clock for the current turn. Idempotent within a
        turn, so it's safe to call after every action. (ap_lock held.)"""
        room = self.ap_room
        if not room:
            return
        game = room["game"]
        if game.phase == "playing" and not room["settled"] and game.turn is not None:
            key = self._ap_turn_key(game)
            task = room.get("turn_task")
            if room.get("turn_key") == key and task is not None and not task.done():
                return  # already counting down for this turn
            self._ap_cancel_turn_timer(room)
            room["turn_key"] = key
            room["turn_deadline"] = time.time() + self.APOLOGIES_TURN_SECONDS
            try:
                room["turn_task"] = asyncio.get_running_loop().create_task(
                    self._ap_turn_timeout(key))
            except RuntimeError:
                room["turn_task"] = None  # no loop (sync tests)
        else:
            self._ap_cancel_turn_timer(room)
            room["turn_deadline"] = None
            room["turn_key"] = None

    async def _ap_turn_timeout(self, turn_key: str) -> None:
        """Play the turn for an AFK player. Real money rides on the pot, so a
        table must never be stuck behind someone who closed the tab."""
        try:
            await asyncio.sleep(self.APOLOGIES_TURN_SECONDS)
        except asyncio.CancelledError:
            return
        async with self.ap_lock:
            room = self.ap_room
            if not room or room["settled"]:
                return
            game = room["game"]
            if game.phase != "playing" or self._ap_turn_key(game) != turn_key:
                return  # they moved in time; a later arm owns the clock now
            game.auto_play()
            await self._ap_settle()
            self._ap_arm_turn_timer()
            await self._ap_broadcast()

    # ── money ───────────────────────────────────────────────────────────
    async def _ap_collect_buyins(self) -> dict:
        """Charge the stake from any seat that is sitting unpaid, validating the
        table first so we never charge for a start the engine would reject."""
        room = self.ap_room
        if not room:
            return {"ok": False, "error": "Unavailable."}

        def _validate():
            if room["game"].phase != "waiting":
                return "Game already started."
            if len(room["seats"]) < self.APOLOGIES_MIN_PLAYERS:
                return "Need at least 2 players."
            return None

        return await self._party_collect_buyins(room, validate=_validate)

    async def _ap_settle(self, *, aborted: bool = False) -> None:
        """Winner takes the whole pot. Nobody home = refund everyone."""
        room = self.ap_room
        game = room and room.get("game")
        if not room or room["settled"] or not game:
            return
        res = game.result()
        if res is None and not aborted:
            return
        room["settled"] = True
        self._ap_cancel_turn_timer(room)
        room["turn_deadline"] = None
        room["turn_key"] = None
        winner_uid = res.get("winner_uid") if res else None
        if winner_uid is None or winner_uid in room["forfeited"]:
            # Aborted, or the only "winner" already forfeited — hand the antes back.
            shares = {s["uid"]: room["stake"] for s in room["seats"].values()}
            await self._party_settle_shares(room, "apologies", shares, set())
            return
        await self._party_settle_shares(room, "apologies",
                                        {winner_uid: room["pot"]}, {winner_uid})

    # ── lobby ───────────────────────────────────────────────────────────
    def _ap_host(self, room: dict) -> str | None:
        return next(iter(room["seats"]), None)

    def _ap_rebuild(self, room: dict, pawns: int):
        """Fresh game with the same people in it. Pawn count is fixed at
        construction (it decides how many pawns each seat gets), so changing it
        means rebuilding — which is only ever allowed before the game starts."""
        game = ApologiesGame(pawns=pawns)
        for cpid, seat in room["seats"].items():
            game.seat(cpid, seat["name"], seat["uid"])
        return game

    def _ap_set_pawns(self, pid: str, raw) -> dict:
        room = self.ap_room
        if not room:
            return {"ok": False, "error": "Unavailable."}
        if pid != self._ap_host(room):
            return {"ok": False, "error": "Only the host can change this."}
        if room["game"].phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        try:
            count = int(raw)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Pawns must be 2, 3 or 4."}
        if count not in (2, 3, 4):
            return {"ok": False, "error": "Pawns must be 2, 3 or 4."}
        room["pawn_count"] = count
        room["game"] = self._ap_rebuild(room, count)
        return {"ok": True}

    async def _ap_back_to_lobby(self) -> dict:
        """Reset a finished game to a fresh lobby, keeping everyone still
        connected seated (unpaid — they buy in again at the next start)."""
        room = self.ap_room
        if not room or not room.get("game"):
            return {"ok": False, "error": "No game."}
        if room["game"].phase != "gameover":
            return {"ok": False, "error": "Finish the game first."}
        seats = {}
        for cpid, conn in room["conns"].items():
            seats[cpid] = {"uid": conn["uid"], "name": conn["name"], "paid": False}
        room["seats"] = seats
        room["game"] = self._ap_rebuild(room, room["pawn_count"])
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        self._ap_cancel_turn_timer(room)
        room["turn_deadline"] = None
        room["turn_key"] = None
        return {"ok": True}

    async def handle_apologies_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.ap_lock:
                room = self.ap_room
                # Reconnect first: rebind this uid's seat even mid-game, so a
                # dropped player returns without paying twice or being locked out.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    self._ap_arm_turn_timer()
                    await self._ap_broadcast()
                else:
                    if room is not None and (room["game"].phase != "waiting"
                                             or room["settled"]
                                             or len(room["seats"]) >= self.APOLOGIES_MAX_PLAYERS):
                        await ws.send_json({"type": "error",
                                            "error": "Game in progress — try again shortly."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._ap_seat_seq += 1
                    pid = f"ap{self._ap_seat_seq}"
                    if room is None:
                        room = {"game": ApologiesGame(), "pawn_count": APOLOGIES_PAWNS,
                                "stake": stake, "pot": 0, "conns": {}, "seats": {},
                                "settled": False, "settle_info": {}, "forfeited": set(),
                                "turn_deadline": None, "turn_task": None, "turn_key": None}
                        self.ap_room = room
                    seated = room["game"].seat(pid, name, uid)
                    if not seated.get("ok"):
                        # Table filled up between the capacity check and here.
                        await lb.server_leaderboard.modify_currency(uid, stake)
                        await ws.send_json({"type": "error", "error": seated.get("error", "Table is full.")})
                        await ws.close()
                        pid = None
                        return ws
                    # paid=True: stake collected at join. After a return-to-lobby
                    # reset, kept seats go unpaid and are re-collected at start.
                    room["seats"][pid] = {"uid": uid, "name": name, "paid": True}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    await self._ap_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.ap_lock:
                    room = self.ap_room
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if mtype == "pawns":
                        res = self._ap_set_pawns(pid, data.get("count"))
                    elif mtype == "start":
                        if pid != self._ap_host(room):
                            res = {"ok": False, "error": "Only the host can start."}
                        else:
                            res = await self._ap_collect_buyins()
                            if res.get("ok"):
                                res = room["game"].start()
                    elif mtype == "draw":
                        res = game.draw(pid)
                    elif mtype == "play":
                        res = game.play(pid, str(data.get("move", "")))
                    elif mtype == "back_to_lobby":
                        res = await self._ap_back_to_lobby()
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    else:
                        await self._ap_settle()
                    self._ap_arm_turn_timer()
                    await self._ap_broadcast()
        except Exception:
            logger.exception("Apologies WS error")
        finally:
            if pid is not None:
                async with self.ap_lock:
                    room = self.ap_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        seat = room["seats"].get(pid)
                        phase = room["game"].phase
                        if not room["settled"] and seat is not None:
                            if phase in ("waiting", "gameover"):
                                if phase == "waiting":
                                    # Refund only a seat that actually paid — after a
                                    # return-to-lobby reset seats are unpaid until start.
                                    if seat.get("paid"):
                                        try:
                                            await lb.server_leaderboard.modify_currency(
                                                seat["uid"], room["stake"])
                                        except Exception:
                                            logger.exception("Apologies lobby refund failed")
                                        room["pot"] -= room["stake"]
                                    room["seats"].pop(pid, None)
                            else:
                                await self._party_forfeit(room, "apologies", seat)
                        room["game"].remove(pid)
                        # remove() may hand the win to the last player standing.
                        await self._ap_settle()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            self._ap_arm_turn_timer()
                            await self._ap_broadcast()
                        else:
                            # Last one out: refund any live lobby antes, then bin the room.
                            if not room["settled"] and room["game"].phase == "waiting":
                                for spid, s in list(room["seats"].items()):
                                    if s.get("paid"):
                                        try:
                                            await lb.server_leaderboard.modify_currency(
                                                s["uid"], room["stake"])
                                        except Exception:
                                            logger.exception("Apologies teardown refund failed")
                            self._ap_cancel_turn_timer(room)
                            self.ap_room = None
        return ws

    # ── Marble Race (server-authoritative physics auto-race, house multiplier) ──
    MARBLE_MAX_PLAYERS = 10
    # Seconds of "get ready" before the marbles drop. Not just theatre: the
    # course payload is ~400-600KB and the client has a kilometre of tube mesh
    # to build from it, so a one-second countdown had playback starting before
    # the track was on screen.
    MARBLE_COUNTDOWN = 3.0
    MARBLE_BUFFER = 1.2      # grace after the last marble lands before settling
    MARBLE_COLORS = [
        "#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4",
        "#42d4f4", "#f032e6", "#ffe119", "#9a6324", "#fabed4",
    ]

    def _marble_state(self, room: dict, pid: str | None, *, spectator: bool,
                      spec_names: list[str]) -> dict:
        st: dict = {
            "type": "state",
            "phase": room["phase"],
            "you": None if spectator else pid,
            "spectator": spectator,
            "spectators": spec_names,
            "min_players": 2,
            "max_players": self.MARBLE_MAX_PLAYERS,
            "players": [
                {"pid": p, "name": s["name"], "wager": s["wager"], "is_you": (p == pid)}
                for p, s in room["seats"].items()
            ],
        }
        if not spectator:
            seat = room["seats"].get(pid)
            st["stake"] = seat["wager"] if seat else 0
        if room["phase"] == "racing":
            st["course"] = room["course"]
            st["paths"] = room["paths"]
            st["finish_times"] = room["finish_times"]
            st["racers"] = room["racers"]
            st["start_at"] = room["start_at"]
            st["duration"] = room["duration"]
            st["server_now"] = time.time()
        elif room["phase"] == "over":
            st["racers"] = room["racers"]
            st["order"] = room["order"]
            st["results"] = room["results"]
            if not spectator:
                st["settle"] = room["settle_info"].get(pid)
        return st

    async def _marble_broadcast(self) -> None:
        room = self.marble_room
        if not room:
            return
        specs = room.get("spectators") or {}
        spec_names = [s["name"] for s in specs.values()]
        for pid, conn in list(room["conns"].items()):
            try:
                await conn["ws"].send_json(self._marble_state(room, pid, spectator=False, spec_names=spec_names))
            except Exception:
                pass
        for s in list(specs.values()):
            try:
                await s["ws"].send_json(self._marble_state(room, None, spectator=True, spec_names=spec_names))
            except Exception:
                pass

    async def _marble_start(self) -> dict:
        """Charge every seat's wager, simulate the whole race, lock in the result,
        and schedule the settle for when playback ends. Charging is atomic — if
        anyone can't cover their wager we refund and refuse the start."""
        room = self.marble_room
        if not room or room["phase"] != "lobby":
            return {"ok": False, "error": "Can't start right now."}
        lb = self.lb
        if lb is None:
            return {"ok": False, "error": "Economy unavailable."}
        seats = list(room["seats"].items())
        if len(seats) < 2:
            return {"ok": False, "error": "Need at least 2 racers."}
        charged: list[tuple[int, int]] = []
        for pid, s in seats:
            w = max(0, int(s["wager"]))
            if w <= 0:
                continue
            d = await lb.server_leaderboard.modify_currency(s["uid"], -w, allow_negative=False)
            if not d.get("success"):
                for uid, cw in charged:  # roll back everyone already charged
                    await lb.server_leaderboard.modify_currency(uid, cw)
                return {"ok": False, "error": f"{s['name']} can't cover their wager."}
            charged.append((s["uid"], w))

        racers = [pid for pid, _ in seats]
        race = MarbleRace(racers, seed=random.randrange(1 << 30))
        await asyncio.to_thread(race.simulate)   # 3-5s of physics — keep it off the loop
        wagers = {pid: max(0, int(room["seats"][pid]["wager"])) for pid in racers}
        room.update(
            phase="racing", course=race.course_geometry(), paths=race.paths(),
            finish_times=race.finish_times(),
            order=race.finish_order, wagers=wagers,
            payouts=marble_payouts(race.finish_order, wagers),
            racers=[{"pid": pid, "name": room["seats"][pid]["name"],
                     "color": self.MARBLE_COLORS[i % len(self.MARBLE_COLORS)]}
                    for i, pid in enumerate(racers)],
            start_at=time.time() + self.MARBLE_COUNTDOWN,
            duration=race.duration, results=None, settle_info={}, settled=False,
        )
        delay = self.MARBLE_COUNTDOWN + race.duration + self.MARBLE_BUFFER
        room["finish_task"] = asyncio.create_task(self._marble_finish(delay))
        return {"ok": True}

    async def _marble_finish(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        async with self.marble_lock:
            room = self.marble_room
            if not room or room["phase"] != "racing" or room["settled"]:
                return
            await self._marble_settle(room)
            room["phase"] = "over"
            await self._marble_broadcast()
            # Everyone left mid-race? They were still paid above — now tidy up.
            if not room["conns"] and not (room.get("spectators") or {}):
                self.marble_room = None

    async def _marble_settle(self, room: dict) -> None:
        """Credit winners their multiplier and audit every racer (winners credited
        now; losers already paid their wager at start). Runs even for racers who
        disconnected mid-race — they wagered, so they get their rightful payout."""
        lb = self.lb
        if lb is None or room["settled"]:
            return
        room["settled"] = True
        results = []
        for pid in room["order"]:
            seat = room["seats"].get(pid)
            info = room["payouts"][pid]
            wager = room["wagers"].get(pid, 0)
            name = seat["name"] if seat else pid
            uid = seat["uid"] if seat else None
            audit_id = None
            if uid is not None and wager > 0:
                if info["payout"] > 0:
                    credit = await lb.server_leaderboard.modify_currency(uid, info["payout"])
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": name}, game_key="marblerace",
                        amount_delta=info["net"], balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="win")
                    audit_id = audit.get("audit_id")
                else:
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": name}, game_key="marblerace",
                        amount_delta=-wager, balance_before=bal, balance_after=bal, outcome="loss")
                    audit_id = audit.get("audit_id")
            if seat is not None:
                room["settle_info"][pid] = {"net": info["net"], "place": info["place"], "audit_id": audit_id}
            results.append({"pid": pid, "name": name, "place": info["place"],
                            "payout": info["payout"], "net": info["net"], "wager": wager})
        room["results"] = results

    def _marble_reset_lobby(self, room: dict) -> None:
        t = room.get("finish_task")
        if t is not None and not t.done():
            t.cancel()
        room.update(phase="lobby", finish_task=None, race=None, course=None, paths=None,
                    racers=[], order=[], payouts={}, wagers={}, results=None,
                    settle_info={}, settled=False, start_at=0.0, duration=0.0)

    MARBLE_BOT_NAMES = ["Roller", "Speedy", "Boulder", "Pinball", "Comet", "Zippy",
                        "Bolt", "Quartz", "Onyx", "Sparkle", "Tumble", "Crash"]

    async def _marble_test_once(self, ws, course: str | None = None) -> None:
        """Stream one private bot-only race to a single (admin) socket — no shared
        room, no wager, no payout, no audit. Pure visual/sim test harness. An
        admin can force a specific course type (else random)."""
        n = random.randint(4, 6)
        names = random.sample(self.MARBLE_BOT_NAMES, n)
        pids = [f"bot{i}" for i in range(n)]
        ctype = course if course in MARBLE_COURSES else None
        race = MarbleRace(pids, seed=random.randrange(1 << 30), course_type=ctype)
        await asyncio.to_thread(race.simulate)
        racers = [{"pid": pids[i], "name": names[i],
                   "color": self.MARBLE_COLORS[i % len(self.MARBLE_COLORS)]} for i in range(n)]
        name_by = {pids[i]: names[i] for i in range(n)}
        base = {"type": "state", "test": True, "you": None, "spectator": False,
                "spectators": [], "players": [], "min_players": 2,
                "max_players": self.MARBLE_MAX_PLAYERS}
        await ws.send_json({**base, "phase": "racing", "course": race.course_geometry(),
                            "paths": race.paths(), "finish_times": race.finish_times(),
                            "racers": racers,
                            "start_at": time.time() + self.MARBLE_COUNTDOWN,
                            "duration": race.duration, "server_now": time.time()})
        await asyncio.sleep(self.MARBLE_COUNTDOWN + race.duration + self.MARBLE_BUFFER)
        results = [{"pid": pid, "name": name_by[pid], "place": i + 1,
                    "payout": 0, "net": 0, "wager": 0} for i, pid in enumerate(race.finish_order)]
        await ws.send_json({**base, "phase": "over", "racers": racers,
                            "order": race.finish_order, "results": results, "settle": None})

    async def _marble_run_test(self, ws, course: str | None = None) -> None:
        await self._marble_test_once(ws, course)
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            try:
                data = msg.json() or {}
            except Exception:
                continue
            if data.get("type") == "test":
                await self._marble_test_once(ws, data.get("course") or course)
            elif data.get("type") == "leave":
                return

    async def handle_marble_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth

            # ── Admin test mode: a private bot-only race (no room/wager/payout) ──
            if first.get("test"):
                if not lb._is_admin_user(uid):
                    await ws.send_json({"type": "error", "error": "Test mode is for admins only."})
                    await ws.close()
                    return ws
                await self._marble_run_test(ws, first.get("course"))
                return ws

            # ── Spectator: watch the lobby / live race (no seat, no wager) ──
            if first.get("spectate"):
                sid = None
                try:
                    async with self.marble_lock:
                        room = self.marble_room
                        if room is None:
                            await ws.send_json({"type": "error", "error": "No marble race to watch right now."})
                            await ws.close()
                            return ws
                        self._marble_seat_seq += 1
                        sid = f"mspec{self._marble_seat_seq}"
                        room.setdefault("spectators", {})[sid] = {"ws": ws, "name": name}
                        await self._marble_broadcast()
                    await self._spectator_wait(ws)
                finally:
                    if sid is not None:
                        async with self.marble_lock:
                            room = self.marble_room
                            if room is not None:
                                (room.get("spectators") or {}).pop(sid, None)
                                await self._marble_broadcast()
                return ws

            try:
                wager = max(0, int(first.get("wager", 0)))
            except (TypeError, ValueError):
                wager = 0

            async with self.marble_lock:
                room = self.marble_room
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._marble_broadcast()
                else:
                    if room is not None and room["phase"] != "lobby":
                        await ws.send_json({"type": "error", "error": "Race in progress — spectate or wait for the next one."})
                        await ws.close()
                        return ws
                    if room is not None and len(room["seats"]) >= self.MARBLE_MAX_PLAYERS:
                        await ws.send_json({"type": "error", "error": "Race lobby is full (max 10)."})
                        await ws.close()
                        return ws
                    self._marble_seat_seq += 1
                    pid = f"mb{self._marble_seat_seq}"
                    if room is None:
                        room = {"phase": "lobby", "conns": {}, "seats": {}, "spectators": {},
                                "finish_task": None, "race": None, "course": None, "paths": None,
                                "racers": [], "order": [], "payouts": {}, "wagers": {},
                                "results": None, "settle_info": {}, "settled": False,
                                "start_at": 0.0, "duration": 0.0}
                        self.marble_room = room
                    room["seats"][pid] = {"uid": uid, "name": name, "wager": wager}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    await self._marble_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.marble_lock:
                    room = self.marble_room
                    if room is None:
                        break
                    res = {"ok": True}
                    if mtype == "wager":
                        # Change your wager in the lobby only.
                        if room["phase"] != "lobby":
                            res = {"ok": False, "error": "Can't change your wager mid-race."}
                        elif pid in room["seats"]:
                            try:
                                room["seats"][pid]["wager"] = max(0, int(data.get("amount", 0)))
                            except (TypeError, ValueError):
                                res = {"ok": False, "error": "Wager must be a number."}
                    elif mtype == "start":
                        res = await self._marble_start()
                    elif mtype == "back_to_lobby":
                        if room["phase"] == "over":
                            self._marble_reset_lobby(room)
                        else:
                            res = {"ok": False, "error": "Finish the race first."}
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    else:
                        await self._marble_broadcast()
        except Exception:
            logger.exception("Marble WS error")
        finally:
            if pid is not None:
                async with self.marble_lock:
                    room = self.marble_room
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        room["conns"].pop(pid, None)
                        # Keep the seat through an active race so a disconnected
                        # racer is still settled their winnings; drop it otherwise.
                        if room["phase"] != "racing":
                            room["seats"].pop(pid, None)
                        if room["conns"]:
                            await self._marble_broadcast()
                        elif room["phase"] != "racing":
                            # Lobby/over with nobody left — tear the room down.
                            self._marble_reset_lobby(room)
                            self.marble_room = None
        return ws

    # ── Poker sit-n-go tournament (fixed stacks, escalating blinds) ─────
    TOURNEY_STACK = 5000
    TOURNEY_BASE_SB = 25
    TOURNEY_HANDS_PER_LEVEL = 4
    TOURNEY_MAX_LEVEL = 6

    def _tour_blinds(self, hands_played: int) -> tuple[int, int]:
        level = min(hands_played // self.TOURNEY_HANDS_PER_LEVEL, self.TOURNEY_MAX_LEVEL)
        sb = self.TOURNEY_BASE_SB * (2 ** level)
        return sb, sb * 2

    async def _tour_broadcast(self) -> None:
        room = self.tour_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                if room["table"] is None:
                    st = {"phase": "lobby", "you": pid,
                          "players": [{"pid": p, "name": s["name"]} for p, s in room["seats"].items()],
                          "can_start": 2 <= len(room["seats"]) <= 8}
                else:
                    st = room["table"].state_for(pid)
                    st["tournament"] = {
                        "level": min(room["hands_played"] // self.TOURNEY_HANDS_PER_LEVEL,
                                     self.TOURNEY_MAX_LEVEL),
                        "blinds": self._tour_blinds(room["hands_played"]),
                        "hands_played": room["hands_played"],
                        "eliminated": [room["seats"][p]["name"] for p in room["eliminated"]
                                       if p in room["seats"]],
                        "champion": room["champion"] and room["seats"].get(room["champion"], {}).get("name"),
                    }
                st["entry"] = room["entry"]
                st["pot"] = room["entry"] * len(room["seats"])
                st["settle"] = room["settle_info"].get(pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    async def _tour_after_hand(self) -> None:
        """At showdown: bust eliminations, champion detection, settle (lock held)."""
        room = self.tour_room
        table = room and room.get("table")
        if not room or not table or table.phase != "showdown":
            return
        room["hands_played"] += 1
        for p in [pl for pl in table.players if pl["stack"] <= 0]:
            table.unseat(p["pid"])
            if p["pid"] not in room["eliminated"]:
                room["eliminated"].append(p["pid"])
        remaining = [pl for pl in table.players if pl["stack"] > 0]
        if len(remaining) == 1 and not room["settled"]:
            room["champion"] = remaining[0]["pid"]
            await self._tour_settle()

    def _tour_back_to_lobby(self) -> dict:
        """Reset a finished tournament to the lobby, keeping connected players
        seated (unpaid — they pay the entry fee again at the next start)."""
        room = self.tour_room
        if not room:
            return {"ok": False, "error": "No tournament."}
        if not room["settled"]:
            return {"ok": False, "error": "Finish the tournament first."}
        seats = {}
        for cpid, conn in room["conns"].items():
            seats[cpid] = {"uid": conn["uid"], "name": conn["name"], "paid": False}
        room["table"] = None
        room["seats"] = seats
        room["eliminated"] = []
        room["champion"] = None
        room["hands_played"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        return {"ok": True}

    async def _tour_settle(self) -> None:
        """Prize split from the entry pool: ≤4 entrants 70/30, 5+ 50/30/20."""
        room = self.tour_room
        if not room or room["settled"] or not room["champion"]:
            return
        room["settled"] = True
        n = len(room["seats"])
        pot = room["entry"] * n
        placements = [room["champion"]] + list(reversed(room["eliminated"]))
        pct = [70, 30] if n <= 4 else [50, 30, 20]
        shares: dict[int, int] = {}
        paid = 0
        for i, p in enumerate(placements[:len(pct)]):
            uid = room["seats"].get(p, {}).get("uid")
            if uid is None:
                continue
            amt = pot * pct[i] // 100
            shares[uid] = shares.get(uid, 0) + amt
            paid += amt
        champ_uid = room["seats"].get(room["champion"], {}).get("uid")
        if champ_uid is not None:
            shares[champ_uid] = shares.get(champ_uid, 0) + (pot - paid)
        room["stake"] = room["entry"]  # _party_settle_shares reads "stake"
        await self._party_settle_shares(room, "pokertourney", shares,
                                        {champ_uid} if champ_uid is not None else set())

    async def handle_pokertourney_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                entry = int(first.get("entry", 0))
            except (TypeError, ValueError):
                entry = 0
            if entry <= 0:
                await ws.send_json({"type": "error", "error": "entry fee must be positive"})
                await ws.close()
                return ws

            async with self.tour_lock:
                room = self.tour_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # the entry fee again / being locked out by the running guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._tour_broadcast()
                else:
                    if room is not None and (room["table"] is not None or room["settled"]
                                             or len(room["seats"]) >= 8):
                        await ws.send_json({"type": "error", "error": "A tournament is already underway."})
                        await ws.close()
                        return ws
                    if room is not None:
                        entry = room["entry"]
                    d = await lb.server_leaderboard.modify_currency(uid, -entry, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the entry fee."})
                        await ws.close()
                        return ws
                    self._tour_seat_seq += 1
                    pid = f"tn{self._tour_seat_seq}"
                    if room is None:
                        room = {"table": None, "entry": entry, "stake": entry, "conns": {},
                                "seats": {}, "eliminated": [], "champion": None,
                                "hands_played": 0, "settled": False, "settle_info": {},
                                "forfeited": set()}
                        self.tour_room = room
                    room["seats"][pid] = {"uid": uid, "name": name, "paid": True}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    await self._tour_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.tour_lock:
                    room = self.tour_room
                    if room is None:
                        break
                    if mtype == "back_to_lobby":
                        rb = self._tour_back_to_lobby()
                        if not rb.get("ok"):
                            await ws.send_json({"type": "error", "error": rb["error"]})
                    elif mtype == "start" and room["table"] is None:
                        if len(room["seats"]) < 2:
                            await ws.send_json({"type": "error", "error": "Need at least 2 players."})
                        else:
                            buy = await self._mp_charge_unpaid(room["seats"].values(), room["entry"])
                            if not buy.get("ok"):
                                await ws.send_json({"type": "error", "error": buy["error"]})
                            else:
                                sb, bb = self._tour_blinds(0)
                                table = PokerTable(small_blind=sb, big_blind=bb)
                                for spid, seat in room["seats"].items():
                                    table.seat(spid, seat["name"], seat["uid"], self.TOURNEY_STACK)
                                table.start_hand()
                                room["table"] = table
                    elif mtype == "deal" and room["table"] is not None:
                        table = room["table"]
                        if table.can_start():
                            table.sb, table.bb = self._tour_blinds(room["hands_played"])
                            table.start_hand()
                    elif mtype == "action" and room["table"] is not None:
                        room["table"].act(pid, str(data.get("action")),
                                          int(data.get("amount", 0) or 0))
                        await self._tour_after_hand()
                    elif mtype == "leave":
                        break
                    await self._tour_broadcast()
        except Exception:
            logger.exception("Poker tournament WS error")
        finally:
            if pid is not None:
                async with self.tour_lock:
                    room = self.tour_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        seat = room["seats"].get(pid)
                        if room["table"] is None and not room["settled"]:
                            if seat is not None:
                                # Refund only a seat that actually paid the entry
                                # (after a return-to-lobby reset seats are unpaid).
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["entry"])
                                    except Exception:
                                        logger.exception("Tournament lobby refund failed")
                                room["seats"].pop(pid, None)
                        elif room["table"] is not None and not room["settled"]:
                            # Mid-tournament bail: folded out and eliminated in
                            # current position; the entry stays in the pool.
                            room["table"].unseat(pid)
                            if pid not in room["eliminated"]:
                                room["eliminated"].append(pid)
                            await self._tour_after_hand()
                            remaining = [pl for pl in room["table"].players if pl["stack"] > 0]
                            if len(remaining) == 1 and not room["settled"]:
                                room["champion"] = remaining[0]["pid"]
                                await self._tour_settle()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._tour_broadcast()
                        else:
                            self.tour_room = None
        return ws

    # ── Same-origin image proxy ─────────────────────────────────────────
    # Discord Activities run in a sandboxed iframe whose CSP blocks images from
    # arbitrary external CDNs (OverFast/Blizzard hero art, Fortnite-API/Epic
    # shop icons). The client routes those URLs through here so they load from
    # the activity's own origin. `<img>` tags can't send an Authorization
    # header, so this endpoint is intentionally unauthenticated; it is locked
    # down instead by: https-only, public-IP-only (no SSRF into the host's
    # private network), image content-types only, a size ceiling and a timeout.
    _IMG_PROXY_MAX_BYTES = 12 * 1024 * 1024  # 12 MB ceiling per image

    async def handle_image_proxy(self, request: web.Request) -> web.StreamResponse:
        raw = request.query.get("url", "")
        parts = urlsplit(raw)
        if parts.scheme != "https" or not parts.hostname:
            raise web.HTTPBadRequest(reason="https url required")
        # SSRF guard — refuse anything resolving to a non-public address.
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise web.HTTPBadRequest(reason="cannot resolve host")
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global or ip.is_reserved:
                raise web.HTTPForbidden(reason="host not allowed")
        try:
            session = await self._client_session()
            async with session.get(raw, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                ctype = resp.headers.get("Content-Type", "")
                if resp.status != 200 or not ctype.startswith("image/"):
                    raise web.HTTPBadGateway(reason="upstream not an image")
                out = web.StreamResponse(status=200, headers={
                    "Content-Type": ctype,
                    "Cache-Control": "public, max-age=86400",
                })
                await out.prepare(request)
                total = 0
                async for chunk in resp.content.iter_chunked(64 * 1024):
                    total += len(chunk)
                    if total > self._IMG_PROXY_MAX_BYTES:
                        break
                    await out.write(chunk)
                await out.write_eof()
                return out
        except aiohttp.ClientError:
            raise web.HTTPBadGateway(reason="fetch failed")

    # ── Game Show Gauntlet (rotating minigames, podium pot split) ───────
    # Per-round time limit (seconds) — relentless pace; tighter on hard.
    GT_ROUND_SECONDS = {"easy": 30, "hard": 20}

    def _gt_arm_timer(self, room) -> None:
        """Set the round deadline when a round opens, clear it otherwise."""
        game = room["game"]
        if game.state_for("")["phase"] == "round":
            dur = self.GT_ROUND_SECONDS.get(game.difficulty, 30)
            room["round_deadline"] = time.time() + dur
        else:
            room["round_deadline"] = None

    async def _gt_broadcast(self) -> None:
        room = self.gt_room
        if not room:
            return
        avatars = self._avatars_for(s["uid"] for s in room["seats"].values())
        now = time.time()
        for pid, conn in list(room["conns"].items()):
            try:
                st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                st["avatars"] = avatars
                # Client corrects its own clock drift against this (the round
                # deadline is in server time; a drifting client clock would
                # otherwise auto-resolve every round instantly).
                st["server_now"] = now
                if st.get("phase") == "round" and room.get("round_deadline"):
                    st["round_deadline"] = room["round_deadline"]
                await conn["ws"].send_json(st)
            except Exception:
                pass

    async def _gt_maybe_fetch_trivia(self) -> None:
        """Inject an opentdb question when a trivia round starts (gt_lock held)."""
        room = self.gt_room
        game = room["game"]
        st = game.state_for("")
        if st.get("phase") != "round" or st.get("round_type") != "trivia" or st.get("trivia"):
            return
        try:
            url = "https://opentdb.com/api.php?amount=1&type=multiple"
            if game.difficulty == "hard":
                url += "&difficulty=hard"
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as resp:
                    data = await resp.json()
            q = data["results"][0]
            correct = html.unescape(q["correct_answer"])
            options = [correct] + [html.unescape(a) for a in q["incorrect_answers"]]
            random.shuffle(options)
            game.set_trivia(html.unescape(q["question"]), options, options.index(correct))
        except Exception:
            logger.exception("Gauntlet trivia fetch failed — using fallback")
            options = ["2", "4", "6", "8"]
            game.set_trivia("How many sides does a square have?", options, 1)

    async def _gt_settle(self) -> None:
        """Podium pot split: 60/30/10 (2 players: 70/30), remainder to 1st."""
        room = self.gt_room
        game = room and room.get("game")
        if not room or room["settled"] or not game:
            return
        res = game.result()
        if not res or game.state_for("")["phase"] != "gameover":
            return
        room["settled"] = True
        pot = room["pot"]
        standings = res["standings"]
        pct = [70, 30] if len(standings) == 2 else [60, 30, 10]
        shares: dict[int, int] = {}
        paid = 0
        for i, row in enumerate(standings[:len(pct)]):
            amt = pot * pct[i] // 100
            shares[row["uid"]] = shares.get(row["uid"], 0) + amt
            paid += amt
        if standings:
            shares[standings[0]["uid"]] = shares.get(standings[0]["uid"], 0) + (pot - paid)
        won = {standings[0]["uid"]} if standings else set()
        await self._party_settle_shares(room, "gauntlet", shares, won)

    def _gt_back_to_lobby(self) -> dict:
        """Reset a finished gauntlet to a fresh waiting lobby, keeping everyone
        still connected seated (unpaid — they buy in again at the next start)."""
        room = self.gt_room
        if not room or not room.get("game"):
            return {"ok": False, "error": "No game."}
        if room["game"].state_for("")["phase"] != "gameover":
            return {"ok": False, "error": "Finish the gauntlet first."}
        old = room["game"]
        rounds = HARD_ROUNDS if old.difficulty == "hard" else EASY_ROUNDS
        game = GauntletTable(rounds=rounds, difficulty=old.difficulty)
        seats = {}
        for cpid, conn in room["conns"].items():
            game.seat(cpid, conn["name"], conn["uid"])
            seats[cpid] = {"uid": conn["uid"], "name": conn["name"], "paid": False}
        room["game"] = game
        room["seats"] = seats
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        return {"ok": True}

    async def handle_gauntlet_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "stake must be positive"})
                await ws.close()
                return ws

            async with self.gt_lock:
                room = self.gt_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # again / being locked out by the in-progress guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._gt_broadcast()
                else:
                    if room is not None and (room["game"].state_for("")["phase"] != "waiting"
                                             or room["settled"] or len(room["seats"]) >= 8):
                        await ws.send_json({"type": "error", "error": "A gauntlet is already running."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._gt_seat_seq += 1
                    pid = f"gt{self._gt_seat_seq}"
                    if room is None:
                        # Room creator picks the difficulty; later joiners inherit it.
                        mode = "hard" if first.get("mode") == "hard" else "easy"
                        rounds = HARD_ROUNDS if mode == "hard" else EASY_ROUNDS
                        room = {"game": GauntletTable(rounds=rounds, difficulty=mode),
                                "stake": stake, "pot": 0,
                                "conns": {}, "seats": {}, "settled": False,
                                "settle_info": {}, "forfeited": set()}
                        self.gt_room = room
                    room["game"].seat(pid, name, uid)
                    room["seats"][pid] = {"uid": uid, "name": name, "paid": True}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    await self._gt_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.gt_lock:
                    room = self.gt_room
                    if room is None:
                        break
                    game = room["game"]
                    res = {"ok": True}
                    if mtype == "back_to_lobby":
                        res = self._gt_back_to_lobby()
                    elif mtype == "start":
                        # Validate BEFORE charging so a short lobby can't debit
                        # everyone for a start the engine will reject.
                        res = await self._party_collect_buyins(
                            room,
                            validate=lambda: None if game.can_start()
                            else "Need 2-8 players in the lobby.",
                        )
                        if res.get("ok"):
                            res = game.start_game()
                        if res.get("ok"):
                            res = game.start_round()
                            await self._gt_maybe_fetch_trivia()
                            if res.get("ok"):
                                self._gt_arm_timer(room)
                    elif mtype == "next":
                        res = game.start_round()
                        if res.get("ok"):
                            await self._gt_maybe_fetch_trivia()
                            self._gt_arm_timer(room)
                    elif mtype == "answer":
                        res = game.answer(pid, data.get("value"))
                    elif mtype == "resolve":
                        res = game.force_resolve()
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    else:
                        await self._gt_settle()
                    await self._gt_broadcast()
        except Exception:
            logger.exception("Gauntlet WS error")
        finally:
            if pid is not None:
                async with self.gt_lock:
                    room = self.gt_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        seat = room["seats"].get(pid)
                        phase = room["game"].state_for("")["phase"]
                        settle_needed = False
                        if not room["settled"] and seat is not None:
                            if phase == "waiting":
                                # Only refund a seat that actually paid — after a
                                # return-to-lobby reset seats are unpaid.
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Gauntlet lobby refund failed")
                                    room["pot"] -= room["stake"]
                                room["seats"].pop(pid, None)
                            else:
                                await self._party_forfeit(room, "gauntlet", seat)
                                settle_needed = True
                        # Always drop the leaver from the roster so it can't go stale.
                        room["game"].remove(pid)
                        if settle_needed:
                            await self._gt_settle()
                        room["conns"].pop(pid, None)
                        if room["conns"]:
                            await self._gt_broadcast()
                        else:
                            self.gt_room = None
        return ws

    # ── Wrestling ring (1v1 PvP, spectators, round-robin queue, winner-take-pot) ──
    WRESTLE_ROUND_SECONDS = 15   # per-round move deadline (idle → auto-block)
    WRESTLE_POST_SECONDS = 6     # KO recap shown before the next bout starts

    async def _wrestle_start_next(self, room: dict, now: float) -> None:
        """Open the next bout: take the front two queued fighters, collect the
        shared buy-in from BOTH (winner takes the 2× pot), and start. A fighter
        who can't cover the buy-in is dropped from the queue with a notice; we
        keep scanning until a payable pair is found or fewer than two remain."""
        if room["match"] is not None:
            return
        lb = self.lb
        buy = int(room.get("buy_in") or 0)
        while room["match"] is None and len(room["queue"]) >= 2:
            a = room["queue"].pop(0)
            b = room["queue"].pop(0)
            ca, cb = room["conns"].get(a), room["conns"].get(b)
            if not ca:
                if cb:
                    room["queue"].insert(0, b)
                continue
            if not cb:
                room["queue"].insert(0, a)
                continue
            if lb is not None and buy > 0:
                da = await lb.server_leaderboard.modify_currency(ca["uid"], -buy, allow_negative=False)
                if not da.get("success"):
                    await self._wrestle_drop_broke(ca["ws"], buy)
                    room["queue"].insert(0, b)   # b stays up front for the next pairing
                    continue
                db = await lb.server_leaderboard.modify_currency(cb["uid"], -buy, allow_negative=False)
                if not db.get("success"):
                    await lb.server_leaderboard.modify_currency(ca["uid"], buy)  # refund a
                    await self._wrestle_drop_broke(cb["ws"], buy)
                    room["queue"].insert(0, a)
                    continue
            room["match"] = WrestleMatch(a, ca["name"], b, cb["name"])
            room["pot"] = buy * 2
            room["settle_info"] = {}
            room["_settled"] = None
            room["_rno"] = room["match"].round_no
            room["round_deadline"] = now + self.WRESTLE_ROUND_SECONDS
            room["next_at"] = None

    @staticmethod
    async def _wrestle_drop_broke(ws, buy: int) -> None:
        try:
            await ws.send_json({"type": "error",
                                "error": f"Not enough Bucks for the {buy:,} buy-in — you've left the queue. Re-enter when you're flush."})
        except Exception:
            pass

    async def _wrestle_settle(self, room: dict) -> None:
        """Pay the winner the pot (their ante back + the loser's) and audit both
        sides exactly once. Antes were taken at bout start, so the net is +buy
        for the winner and -buy for the loser (PvP — the house nets zero)."""
        m = room["match"]
        if not m or m.phase != "over" or room.get("_settled") is m:
            return
        room["_settled"] = m
        room["wins"][m.winner] = room["wins"].get(m.winner, 0) + 1  # session tally
        lb = self.lb
        buy = int(room.get("buy_in") or 0)
        if lb is None or buy <= 0:
            return
        cw = room["conns"].get(m.winner)
        cl = room["conns"].get(m.loser)
        pot = buy * 2
        try:
            if cw:
                credit = await lb.server_leaderboard.modify_currency(cw["uid"], pot)
                audit = await lb._record_audited_transaction(
                    user_id=cw["uid"], user_identity={"username": cw["name"]},
                    game_key="wrestling", amount_delta=buy,
                    balance_before=credit["previous_balance"], balance_after=credit["new_balance"],
                    outcome="win")
                await lb.server_leaderboard.record_game_result(cw["uid"], "wrestling", True)
                room["settle_info"][m.winner] = {"net": buy, "outcome": "win", "audit_id": audit.get("audit_id")}
            elif cl:
                # Winner already gone — refund the loser their ante rather than
                # let the pot vanish into the house.
                await lb.server_leaderboard.modify_currency(cl["uid"], buy)
                return
            if cl:
                stats = await lb.server_leaderboard.get_user_stats(cl["uid"])
                bal = stats.get("currency", 0)
                audit = await lb._record_audited_transaction(
                    user_id=cl["uid"], user_identity={"username": cl["name"]},
                    game_key="wrestling", amount_delta=-buy,
                    balance_before=bal, balance_after=bal, outcome="loss")
                await lb.server_leaderboard.record_game_result(cl["uid"], "wrestling", False)
                room["settle_info"][m.loser] = {"net": -buy, "outcome": "loss", "audit_id": audit.get("audit_id")}
        except Exception:
            logger.exception("Wrestle settle failed")

    def _wrestle_after_action(self, room: dict, now: float) -> None:
        """Refresh timers after a move/forfeit: a fresh round arms a new deadline
        (only when the round number changes, so one fighter's pick can't extend
        it); a finished bout schedules the rotation. (Money settles separately
        via _wrestle_settle so it can be awaited.)"""
        m = room["match"]
        if m and m.phase == "choosing":
            if room.get("_rno") != m.round_no:
                room["_rno"] = m.round_no
                room["round_deadline"] = now + self.WRESTLE_ROUND_SECONDS
        elif m and m.phase == "over":
            room["round_deadline"] = None
            if room.get("next_at") is None:
                room["next_at"] = now + self.WRESTLE_POST_SECONDS

    async def _wrestle_tick(self, room: dict, now: float) -> bool:
        """Drive time-based progress: auto-resolve an idle round, rotate to the
        next bout after a KO, and fill an empty ring. Returns True if anything
        changed (→ rebroadcast)."""
        changed = False
        m = room["match"]
        if m and m.phase == "choosing" and room.get("round_deadline") and now >= room["round_deadline"]:
            m.force_missing("block")
            self._wrestle_after_action(room, now)
            await self._wrestle_settle(room)
            changed = True
        elif m and m.phase == "over":
            await self._wrestle_settle(room)
            if room.get("next_at") is None:
                room["next_at"] = now + self.WRESTLE_POST_SECONDS
                changed = True
            elif now >= room["next_at"]:
                # Rotate: both fighters head to the back of the queue (round-robin).
                for p in (m.winner, m.loser):
                    if p in room["conns"]:
                        room["queue"].append(p)
                room["match"] = None
                room["next_at"] = None
                room["round_deadline"] = None
                changed = True
        if room["match"] is None and len(room["queue"]) >= 2:
            await self._wrestle_start_next(room, now)
            changed = True
        return changed

    async def _wrestle_watchdog(self, room: dict) -> None:
        """Single timekeeper for the ring; self-terminates when the room is gone."""
        try:
            while True:
                await asyncio.sleep(2)
                async with self.wrestle_lock:
                    if self.wrestle_room is not room:
                        return
                    if await self._wrestle_tick(room, time.time()):
                        await self._wrestle_broadcast()
        except asyncio.CancelledError:
            pass

    def _wrestle_state(self, room: dict, pid: str, now: float) -> dict:
        m = room["match"]
        if m:
            st = m.state_for(pid)
            st["state"] = "post" if m.phase == "over" else "fighting"
            for f in st.get("fighters", []):
                c = room["conns"].get(f["pid"])
                f["uid"] = c["uid"] if c else None
        else:
            st = {"state": "idle", "phase": "idle", "fighters": [], "round_no": 0,
                  "last": None, "winner": None, "loser": None, "ko": False,
                  "your_move": None, "you_are_fighter": False}
        if m and pid in m.pids:
            role = "fighter"
        elif pid in room["queue"]:
            role = "queued"
            st["queue_pos"] = room["queue"].index(pid) + 1
        else:
            role = "spectator"
        st["your_role"] = role
        st["queue"] = [{"name": room["conns"][q]["name"], "wins": room["wins"].get(q, 0)}
                       for q in room["queue"] if q in room["conns"]]
        st["standings"] = sorted(
            ({"pid": p, "name": c["name"], "uid": c["uid"], "wins": room["wins"].get(p, 0)}
             for p, c in room["conns"].items()),
            key=lambda x: -x["wins"],
        )
        st["you"] = pid
        st["buy_in"] = int(room.get("buy_in") or 0)
        st["pot"] = int(room.get("pot") or 0)
        st["settle"] = room.get("settle_info", {}).get(pid)
        st["round_deadline"] = room.get("round_deadline")
        st["next_at"] = room.get("next_at")
        st["server_now"] = now
        return st

    async def _wrestle_broadcast(self) -> None:
        room = self.wrestle_room
        if not room:
            return
        now = time.time()
        avatars = self._avatars_for(c["uid"] for c in room["conns"].values())
        for pid, conn in list(room["conns"].items()):
            try:
                st = self._wrestle_state(room, pid, now)
                st["avatars"] = avatars
                await conn["ws"].send_json(st)
            except Exception:
                pass
        for sid, s in list(room["spectators"].items()):
            try:
                st = self._wrestle_state(room, self.SPECTATOR_PID, now)
                st["spectator"] = True
                st["avatars"] = avatars
                await s["ws"].send_json(st)
            except Exception:
                pass

    async def handle_wrestle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        pid = None
        sid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            spectate = bool(first.get("spectate"))
            try:
                want_buy = int(first.get("buyin", 0))
            except (TypeError, ValueError):
                want_buy = 0

            async with self.wrestle_lock:
                room = self.wrestle_room
                if room is None:
                    room = {"conns": {}, "queue": [], "match": None, "wins": {},
                            "spectators": {}, "round_deadline": None, "next_at": None,
                            "watchdog": None, "_rno": 0, "buy_in": 0, "pot": 0,
                            "settle_info": {}, "_settled": None}
                    self.wrestle_room = room
                if spectate:
                    self._wrestle_seq += 1
                    sid = f"wspec{self._wrestle_seq}"
                    room["spectators"][sid] = {"ws": ws, "name": name}
                else:
                    # The first fighter to sit sets the shared buy-in; later
                    # fighters match it (the lobby shows it after they join).
                    if not room.get("buy_in"):
                        if want_buy <= 0:
                            await ws.send_json({"type": "error", "error": "Set a positive buy-in to open the ring."})
                            await ws.close()
                            return ws
                        room["buy_in"] = want_buy
                    # Reconnect: rebind this Discord user's existing fighter
                    # seat (preserving wins/queue/match position) instead of
                    # minting a new pid — that minted a live duplicate
                    # standings row and a second queue entry mid-session.
                    existing_pid = next(
                        (p for p, c in room["conns"].items() if c["uid"] == uid), None)
                    if existing_pid is not None:
                        pid = existing_pid
                        old = room["conns"].get(pid)
                        if old is not None and old.get("ws") is not ws:
                            try:
                                await old["ws"].close()
                            except Exception:
                                pass
                        room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    else:
                        self._wrestle_seq += 1
                        pid = f"w{self._wrestle_seq}"
                        room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                        room["wins"].setdefault(pid, 0)
                        room["queue"].append(pid)
                        if not room.get("watchdog"):
                            room["watchdog"] = asyncio.create_task(self._wrestle_watchdog(room))
                        await self._wrestle_start_next(room, time.time())
                await self._wrestle_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.wrestle_lock:
                    room = self.wrestle_room
                    if room is None:
                        break
                    if mtype == "move" and pid and room["match"] is not None:
                        res = room["match"].choose(pid, data.get("move"))
                        if not res.get("ok"):
                            try:
                                await ws.send_json({"type": "error", "error": res.get("error", "Invalid move")})
                            except Exception:
                                pass
                        else:
                            self._wrestle_after_action(room, time.time())
                            await self._wrestle_settle(room)
                    elif mtype == "enqueue" and pid:
                        # Re-enter the rotation (e.g. after sitting out or being
                        # dropped for funds). No-op if already queued/fighting.
                        m = room["match"]
                        fighting = bool(m and pid in m.pids and m.phase != "over")
                        if pid not in room["queue"] and not fighting:
                            room["queue"].append(pid)
                            await self._wrestle_start_next(room, time.time())
                    elif mtype == "dequeue" and pid:
                        if pid in room["queue"]:
                            room["queue"].remove(pid)  # sit out (no ante taken yet)
                    elif mtype == "leave":
                        break
                    await self._wrestle_broadcast()
        except Exception:
            logger.exception("Wrestle WS error")
        finally:
            async with self.wrestle_lock:
                room = self.wrestle_room
                if room is not None:
                    if sid is not None:
                        room["spectators"].pop(sid, None)
                    # If a reconnect took over this pid, the live conn is a
                    # different socket — this stale socket must not forfeit the
                    # bout or drop the fighter.
                    if pid is not None and room["conns"].get(pid, {}).get("ws") is ws:
                        m = room["match"]
                        if m and pid in m.pids and m.phase != "over":
                            m.forfeit(pid)            # bailing mid-bout = a loss
                            self._wrestle_after_action(room, time.time())
                            await self._wrestle_settle(room)
                        room["queue"] = [q for q in room["queue"] if q != pid]
                        room["conns"].pop(pid, None)
                        room["wins"].pop(pid, None)
                    if not room["conns"] and not room["spectators"]:
                        self.wrestle_room = None  # watchdog sees the swap and exits
                    else:
                        await self._wrestle_broadcast()
        return ws


    # ── Dogbowl ────────────────────────────────────────────────────────────

    async def _db_broadcast(self) -> None:
        room = self.db_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                if room["game"] is None:
                    st = {
                        "phase": "lobby",
                        "you": pid,
                        "players": [
                            {"pid": p, "name": s["name"], "animal": s.get("animal", "🐕"),
                             "safe": False}
                            for p, s in room["seats"].items()
                        ],
                        "can_start": len(room["seats"]) >= 3,
                        "active_pids": list(room["seats"].keys()),
                        "guesser": None,
                        "countdown_deadline": None,
                        "guess_deadline": None,
                        "your_choice": None,
                        "active_count": len(room["seats"]),
                        "round_no": 0,
                        "log": [],
                    }
                else:
                    st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                await conn["ws"].send_json(st)
            except Exception:
                pass

    def _db_back_to_lobby(self) -> dict:
        """Reset a finished game to the lobby, keeping everyone still connected
        seated (with their animal, unpaid — they buy in again at next start)."""
        room = self.db_room
        if not room or room["game"] is None:
            return {"ok": False, "error": "No game."}
        if room["game"].phase != "gameover":
            return {"ok": False, "error": "Finish the game first."}
        new_seats = {}
        for cpid, conn in room["conns"].items():
            old = room["seats"].get(cpid) or {}
            new_seats[cpid] = {"uid": conn["uid"], "name": conn["name"],
                               "animal": old.get("animal", "🐕"), "paid": False}
        room["game"] = None
        room["seats"] = new_seats
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        return {"ok": True}

    async def _db_settle(self) -> None:
        """Loser loses stake; non-losers split pot equally."""
        room = self.db_room
        game = room and room.get("game")
        if not room or room["settled"] or not game:
            return
        res = game.result()
        if not res:
            return
        room["settled"] = True
        lb = self.lb
        if lb is None:
            return
        loser_uid = res["loser_uid"]
        n = len(room["seats"])
        non_losers = [(p, s) for p, s in room["seats"].items()
                      if s["uid"] != loser_uid and s["uid"] not in room["forfeited"]]
        # Each non-loser gets their stake back + equal share of pot − their stake
        # Pot = n * stake. Non-losers collectively get pot, split (n-1) ways.
        if len(non_losers) > 0:
            payout_each = room["pot"] // len(non_losers)
            remainder = room["pot"] - payout_each * len(non_losers)
        else:
            payout_each = 0
            remainder = 0
        first = True
        for p, seat in room["seats"].items():
            uid = seat["uid"]
            if uid in room["forfeited"]:
                continue
            won = uid != loser_uid
            try:
                if won:
                    credit_amt = payout_each + (remainder if first else 0)
                    first = False
                    credit = await lb.server_leaderboard.modify_currency(uid, credit_amt)
                    net = credit_amt - room["stake"]
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="dogbowl", amount_delta=net,
                        balance_before=credit["previous_balance"],
                        balance_after=credit["new_balance"], outcome="win",
                    )
                    room["settle_info"][p] = {
                        "net": net, "outcome": "win",
                        "audit_id": audit.get("audit_id"),
                    }
                else:
                    # Loser — stake already deducted, just audit the loss
                    stats = await lb.server_leaderboard.get_user_stats(uid)
                    bal = stats.get("currency", 0)
                    audit = await lb._record_audited_transaction(
                        user_id=uid, user_identity={"username": seat["name"]},
                        game_key="dogbowl", amount_delta=-room["stake"],
                        balance_before=bal + room["stake"], balance_after=bal,
                        outcome="loss",
                    )
                    room["settle_info"][p] = {
                        "net": -room["stake"], "outcome": "loss",
                        "audit_id": audit.get("audit_id"),
                    }
                await lb.server_leaderboard.record_game_result(uid, "dogbowl", won)
            except Exception:
                logger.exception("Dogbowl settle error for uid %s", uid)

    async def _db_countdown_task(self) -> None:
        """Wait for countdown to expire then advance the round.

        advance_to_guessing() resolves immediately when the guesser pre-submitted
        a guess during countdown (phase becomes reveal/gameover). Otherwise the
        fallback guessing phase starts and a timeout task is launched.
        """
        from utils.dogbowl_game import COUNTDOWN_SECONDS
        await asyncio.sleep(COUNTDOWN_SECONDS + 0.3)  # small buffer
        async with self.db_lock:
            room = self.db_room
            if not room or not room["game"]:
                return
            game: DogbowlGame = room["game"]
            if game.phase != "countdown":
                return
            game.advance_to_guessing()
            if game.phase == "guessing":
                # Fallback: guesser didn't pre-submit, start guess timeout
                task = asyncio.create_task(self._db_guess_timeout_task())
                room["pending_tasks"].add(task)
                task.add_done_callback(room["pending_tasks"].discard)
            elif game.phase == "gameover":
                # Guesser pre-submitted and the round ended the game
                await self._db_settle()
            await self._db_broadcast()

    async def _db_guess_timeout_task(self) -> None:
        """Auto-guess if guesser goes AFK."""
        from utils.dogbowl_game import GUESS_SECONDS
        await asyncio.sleep(GUESS_SECONDS + 0.5)
        async with self.db_lock:
            room = self.db_room
            if not room or not room["game"]:
                return
            game: DogbowlGame = room["game"]
            if game.phase != "guessing":
                return
            game.auto_guess()
            await self._db_settle()
            await self._db_broadcast()

    async def handle_dogbowl_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            try:
                stake = int(first.get("stake", 0))
            except (TypeError, ValueError):
                stake = 0
            if stake <= 0:
                await ws.send_json({"type": "error", "error": "Stake must be positive."})
                await ws.close()
                return ws
            animal = first.get("animal", "🐕")
            if animal not in DB_ANIMAL_OPTIONS:
                animal = "🐕"

            async with self.db_lock:
                room = self.db_room
                # Reconnect: rebind this uid's existing seat instead of paying
                # again / being locked out by the in-progress guard.
                existing = await self._mp_reconnect(room["conns"], uid, ws) if room is not None else None
                if existing is not None:
                    pid = existing
                    await self._db_broadcast()
                else:
                    if room is not None and room["game"] is not None:
                        await ws.send_json({"type": "error", "error": "A game is already underway."})
                        await ws.close()
                        return ws
                    if room is not None:
                        stake = room["stake"]
                    if room is not None and len(room["seats"]) >= 8:
                        await ws.send_json({"type": "error", "error": "Table is full (8)."})
                        await ws.close()
                        return ws
                    d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                    if not d.get("success"):
                        await ws.send_json({"type": "error", "error": "Insufficient funds for the stake."})
                        await ws.close()
                        return ws
                    self._db_seat_seq += 1
                    pid = f"db{self._db_seat_seq}"
                    if room is None:
                        room = {
                            "game": None,
                            "stake": stake,
                            "pot": 0,
                            "conns": {},
                            "seats": {},
                            "settled": False,
                            "settle_info": {},
                            "forfeited": set(),
                            "pending_tasks": set(),
                        }
                        self.db_room = room
                    room["seats"][pid] = {"uid": uid, "name": name, "animal": animal, "paid": True}
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    room["pot"] += stake
                    await self._db_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.db_lock:
                    room = self.db_room
                    if room is None:
                        break
                    res = {"ok": True}
                    if mtype == "back_to_lobby":
                        res = self._db_back_to_lobby()
                    elif mtype == "start" and room["game"] is None:
                        if len(room["seats"]) < 3:
                            res = {"ok": False, "error": "Need at least 3 players."}
                        else:
                            res = await self._party_collect_buyins(room)
                        if res.get("ok"):
                            game = DogbowlGame()
                            for spid, seat in room["seats"].items():
                                game.seat(spid, seat["name"], seat["uid"],
                                          seat.get("animal", "🐕"))
                            game.start_game()
                            room["game"] = game
                            # Start countdown watchdog
                            task = asyncio.create_task(self._db_countdown_task())
                            room["pending_tasks"].add(task)
                            task.add_done_callback(room["pending_tasks"].discard)
                    elif room["game"] is not None:
                        game = room["game"]
                        if mtype == "choice":
                            res = game.submit_choice(pid, data.get("value", "keep"))
                        elif mtype == "guess":
                            try:
                                guess_val = int(data.get("value", 0))
                            except (TypeError, ValueError):
                                guess_val = 0
                            res = game.submit_guess(pid, guess_val)
                            # Only settle if the round actually resolved (not a deferred
                            # countdown pre-submit — those resolve at countdown expiry)
                            if res.get("ok") and not res.get("deferred"):
                                await self._db_settle()
                        elif mtype == "next_round":
                            res = game.next_round()
                            if res.get("ok") and game.phase == "countdown":
                                task = asyncio.create_task(self._db_countdown_task())
                                room["pending_tasks"].add(task)
                                task.add_done_callback(room["pending_tasks"].discard)
                        elif mtype == "leave":
                            break
                    elif mtype == "leave":
                        break
                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    await self._db_broadcast()
        except Exception:
            logger.exception("Dogbowl WS error")
        finally:
            if pid is not None:
                async with self.db_lock:
                    room = self.db_room
                    # Skip teardown if a reconnect has taken over this seat.
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        seat = room["seats"].get(pid)
                        room["conns"].pop(pid, None)
                        if room["game"] is None and not room["settled"]:
                            # Lobby leave — refund only a seat that actually paid
                            # (after a return-to-lobby reset seats are unpaid).
                            if seat is not None:
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(
                                            seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Dogbowl lobby refund failed")
                                    room["pot"] -= room["stake"]
                                room["seats"].pop(pid, None)
                        elif room["game"] is not None and not room["settled"] and seat is not None:
                            # Mid-game disconnect: treat as safe/removed
                            game = room["game"]
                            if game.phase not in ("gameover", "waiting"):
                                was_guesser = (game._guesser_pid() == pid)
                                game.remove_disconnected(pid)
                                if uid not in room["forfeited"]:
                                    room["forfeited"].add(seat["uid"])
                                    try:
                                        stats = await lb.server_leaderboard.get_user_stats(
                                            seat["uid"])
                                        bal = stats.get("currency", 0)
                                        await lb._record_audited_transaction(
                                            user_id=seat["uid"],
                                            user_identity={"username": seat["name"]},
                                            game_key="dogbowl",
                                            amount_delta=-room["stake"],
                                            balance_before=bal, balance_after=bal,
                                            outcome="forfeit",
                                        )
                                        await lb.server_leaderboard.record_game_result(
                                            seat["uid"], "dogbowl", False)
                                    except Exception:
                                        logger.exception("Dogbowl forfeit audit failed")
                                # If guesser disconnected mid-round, auto-advance
                                if game.phase in ("countdown", "guessing") and was_guesser:
                                    if game.phase == "countdown":
                                        game.advance_to_guessing()
                                        if game.phase == "guessing":
                                            # Fallback guessing phase started
                                            task = asyncio.create_task(self._db_guess_timeout_task())
                                            room["pending_tasks"].add(task)
                                            task.add_done_callback(room["pending_tasks"].discard)
                                    elif game.phase == "guessing":
                                        game.auto_guess()
                                if game.phase == "gameover":
                                    await self._db_settle()
                        if not room["conns"]:
                            self.db_room = None
                        else:
                            await self._db_broadcast()
        return ws

    # ═══════════════════════════════════════════════════════════════════════════
    #  Orbital Golf
    # ═══════════════════════════════════════════════════════════════════════════

    async def _og_broadcast(self, shot_event: dict | None = None) -> None:
        room = self.og_room
        if not room:
            return
        for pid, conn in list(room["conns"].items()):
            try:
                if room["game"] is None:
                    st: dict = {
                        "phase": "waiting",
                        "you": pid,
                        "players": [
                            {"pid": s["pid"], "name": s["name"]}
                            for s in room["seats"].values()
                        ],
                        "current_hole": 0,
                        "current_player": None,
                        "awaiting_result": None,
                        "is_your_turn": False,
                    }
                else:
                    st = room["game"].state_for(pid)
                st["stake"] = room["stake"]
                st["pot"] = room["pot"]
                st["settle"] = room["settle_info"].get(pid)
                st["shot_event"] = shot_event
                await conn["ws"].send_json(st)
            except Exception:
                pass

    def _og_back_to_lobby(self) -> dict:
        """Reset a finished round to the lobby, keeping connected players seated
        (unpaid — they buy in again at the next start). og conns hold only the
        socket, so rebuild seats from the existing seat records."""
        room = self.og_room
        if not room or room["game"] is None:
            return {"ok": False, "error": "No game."}
        if room["game"].phase != "gameover":
            return {"ok": False, "error": "Finish the round first."}
        new_seats = {}
        for cpid in room["conns"]:
            old = room["seats"].get(cpid)
            if old:
                new_seats[cpid] = {"pid": cpid, "name": old["name"],
                                   "uid": old["uid"], "paid": False}
        room["game"] = None
        room["seats"] = new_seats
        room["pot"] = 0
        room["settled"] = False
        room["settle_info"] = {}
        room["forfeited"] = set()
        return {"ok": True}

    async def _og_settle(self) -> None:
        lb = self.lb
        room = self.og_room
        if not room or room["settled"]:
            return
        game: OrbitalGolfGame = room["game"]
        r = game.result()
        if r is None:
            return
        room["settled"] = True
        winner_pid = r["winner_pid"]
        pot = room["pot"]
        seats = room["seats"]

        # Winners are everyone tied at the best (winning) score, excluding any
        # who forfeited — their lost stake was already audited at disconnect.
        best = game._total(winner_pid)
        winner_uids = [seats[p]["uid"] for p in seats
                       if game._total(p) == best and seats[p]["uid"] not in room["forfeited"]]
        shares = self._split_even(pot, winner_uids)  # remainder to first winner

        settle_info: dict[str, dict] = {}
        for pid, seat in seats.items():
            uid = seat["uid"]
            if uid in room["forfeited"]:
                # Already audited as a loss when they bailed — don't double-count.
                settle_info[pid] = {"delta": -room["stake"], "outcome": "loss"}
                continue
            share = int(shares.get(uid, 0))
            net = share - room["stake"]
            won = share > 0
            try:
                stats = await lb.server_leaderboard.get_user_stats(uid)
                bal = stats.get("currency", 0)
                if share > 0:
                    await lb.server_leaderboard.modify_currency(uid, share)
                bal_after = bal + share
                await lb._record_audited_transaction(
                    user_id=uid,
                    user_identity={"username": seat["name"]},
                    game_key="orbital_golf",
                    amount_delta=net,
                    balance_before=bal,
                    balance_after=bal_after,
                    outcome="win" if won else "loss",
                )
                await lb.server_leaderboard.record_game_result(uid, "orbital_golf", won)
            except Exception:
                logger.exception("Orbital Golf settle error for %s", uid)
            settle_info[pid] = {"delta": net, "outcome": "win" if won else "loss"}

        room["settle_info"] = settle_info

    async def handle_orbital_golf_ws(self, request: web.Request) -> web.WebSocketResponse:
        lb = self.lb
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)

        pid: str | None = None
        uid: int | None = None

        try:
            async for raw_msg in ws:
                if raw_msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    msg = json.loads(raw_msg.data)
                except Exception:
                    continue

                mtype = msg.get("type", "")

                # ── First message: auth + join ────────────────────────────────
                if pid is None:
                    res = await self._resolve_user(msg)
                    if not res.get("ok"):
                        await ws.send_json({"type": "error", "error": res.get("error", "Auth failed")})
                        break
                    uid = res["user_id"]
                    name = res.get("display_name") or res.get("username") or f"Player{uid}"
                    stake = int(msg.get("stake", 500))
                    if stake < 100:
                        await ws.send_json({"type": "error", "error": "Min stake is 100."})
                        break

                    async with self.og_lock:
                        room = self.og_room
                        # Validate room stake consistency
                        if room is not None and room["stake"] != stake:
                            await ws.send_json({"type": "error", "error": "Stake must match existing room."})
                            break
                        # Reconnect: rebind this Discord user's existing seat
                        # instead of charging another stake and creating a
                        # phantom duplicate seat.
                        existing_pid = None
                        if room is not None:
                            existing_pid = next(
                                (p for p, s in room["seats"].items() if s["uid"] == uid),
                                None,
                            )
                        if existing_pid is not None:
                            pid = existing_pid
                            old = room["conns"].get(pid)
                            if old is not None and old.get("ws") is not ws:
                                try:
                                    await old["ws"].close()
                                except Exception:
                                    pass
                            room["conns"][pid] = {"ws": ws}
                            await self._og_broadcast()
                            continue
                        # A genuinely new player can't buy in once a game is
                        # underway or the pot has settled.
                        if room is not None and (room["game"] is not None or room["settled"]):
                            await ws.send_json({"type": "error", "error": "A game is in progress — try again shortly."})
                            break
                        if room is not None and len(room["seats"]) >= 4:
                            await ws.send_json({"type": "error", "error": "Room is full."})
                            break
                        # Deduct stake atomically — allow_negative=False is the
                        # guard (a separate read-then-deduct races concurrent
                        # spends in other games and can go negative).
                        try:
                            d = await lb.server_leaderboard.modify_currency(uid, -stake, allow_negative=False)
                        except Exception:
                            await ws.send_json({"type": "error", "error": "Balance error."})
                            break
                        if not d.get("success"):
                            await ws.send_json({"type": "error", "error": "Insufficient funds."})
                            break

                        self._og_seat_seq += 1
                        pid = f"og{self._og_seat_seq}"

                        seat = {"pid": pid, "name": name, "uid": uid, "paid": True}

                        if room is None:
                            room = {
                                "game": None,
                                "stake": stake,
                                "pot": stake,
                                "conns": {},
                                "seats": {pid: seat},
                                "settled": False,
                                "settle_info": {},
                                "forfeited": set(),
                            }
                            self.og_room = room
                        else:
                            room["pot"] += stake
                            room["seats"][pid] = seat

                        room["conns"][pid] = {"ws": ws}
                    await self._og_broadcast()
                    continue

                # ── Subsequent messages ───────────────────────────────────────
                res: dict = {"ok": True}

                async with self.og_lock:
                    room = self.og_room
                    if room is None:
                        continue

                    game: OrbitalGolfGame | None = room["game"]

                    if mtype == "back_to_lobby":
                        res = self._og_back_to_lobby()
                    elif mtype == "start":
                        if game is not None:
                            res = {"ok": False, "error": "Already started."}
                        elif len(room["seats"]) < 2:
                            res = {"ok": False, "error": "Need at least 2 players."}
                        elif list(room["seats"])[0] != pid:
                            res = {"ok": False, "error": "Only the host can start."}
                        else:
                            res = await self._party_collect_buyins(room)
                        if res.get("ok") and game is None and mtype == "start":
                            g = OrbitalGolfGame()
                            for s in room["seats"].values():
                                g.seat(s["pid"], s["name"], s["uid"])
                            res = g.start_game()
                            if res.get("ok"):
                                room["game"] = g

                    elif mtype == "shot" and game is not None:
                        angle = msg.get("angle", 0.0)
                        power = msg.get("power", 0.0)
                        res = game.shot(pid, angle, power)
                        if res.get("ok"):
                            shot_event = {
                                "pid": pid,
                                "hole": game.current_hole,
                                "angle": res["angle"],
                                "power": res["power"],
                                "strokes": res["strokes"],
                            }
                            await self._og_broadcast(shot_event=shot_event)
                            continue

                    elif mtype == "result" and game is not None:
                        outcome = msg.get("outcome", "miss")
                        if outcome not in ("sink", "miss"):
                            res = {"ok": False, "error": "Invalid outcome."}
                        else:
                            res = game.report_result(pid, outcome)
                            if res.get("ok") and game.phase == "gameover":
                                await self._og_settle()

                    elif mtype == "leave":
                        break

                    if not res.get("ok"):
                        try:
                            await ws.send_json({"type": "error", "error": res.get("error", "Invalid action")})
                        except Exception:
                            pass
                    await self._og_broadcast()

        except Exception:
            logger.exception("Orbital Golf WS error")
        finally:
            if pid is not None:
                async with self.og_lock:
                    room = self.og_room
                    # A reconnect may have taken over this pid — if the live
                    # conn is a different socket, this stale socket must not
                    # remove the seat or refund.
                    owned = room is not None and room["conns"].get(pid, {}).get("ws") is ws
                    if room is not None and owned:
                        seat = room["seats"].get(pid)
                        room["conns"].pop(pid, None)

                        if room["game"] is None and not room["settled"]:
                            # Lobby disconnect — refund only a seat that paid
                            # (after a return-to-lobby reset seats are unpaid).
                            if seat is not None:
                                if seat.get("paid"):
                                    try:
                                        await lb.server_leaderboard.modify_currency(
                                            seat["uid"], room["stake"])
                                    except Exception:
                                        logger.exception("Orbital Golf lobby refund failed")
                                    room["pot"] -= room["stake"]
                                room["seats"].pop(pid, None)

                        elif room["game"] is not None and not room["settled"] and seat is not None:
                            game = room["game"]
                            if game.phase not in ("gameover", "waiting"):
                                game.remove_disconnected(pid)
                                if seat["uid"] not in room["forfeited"]:
                                    room["forfeited"].add(seat["uid"])
                                    try:
                                        stats = await lb.server_leaderboard.get_user_stats(
                                            seat["uid"])
                                        bal = stats.get("currency", 0)
                                        await lb._record_audited_transaction(
                                            user_id=seat["uid"],
                                            user_identity={"username": seat["name"]},
                                            game_key="orbital_golf",
                                            amount_delta=-room["stake"],
                                            balance_before=bal,
                                            balance_after=bal,
                                            outcome="forfeit",
                                        )
                                        await lb.server_leaderboard.record_game_result(
                                            seat["uid"], "orbital_golf", False)
                                    except Exception:
                                        logger.exception("Orbital Golf forfeit audit failed")
                                if game.phase == "gameover":
                                    await self._og_settle()

                        if not room["conns"]:
                            self.og_room = None
                        else:
                            await self._og_broadcast()
        return ws


    # ── Movie Theater (Watch Party) ───────────────────────────────────────────

    async def _th_broadcast(self) -> None:
        room = self.th_room
        if not room:
            return
        players = sorted(
            [
                {
                    "pid": p,
                    "name": s["name"],
                    "seat_idx": s["seat_idx"],
                    "cosmetics": s.get("cosmetics", {}),
                }
                for p, s in room["seats"].items()
            ],
            key=lambda x: x["seat_idx"],
        )
        base = {
            "host_pid": room["host_pid"],
            "players": players,
            "playback": dict(room["playback"]),
            "emotes": list(room["emotes"][-30:]),
            "server_now": time.time(),
        }
        for pid, conn in list(room["conns"].items()):
            try:
                await conn["ws"].send_json({**base, "you": pid})
            except Exception:
                pass

    async def handle_theater_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        lb = self.lb
        if lb is None:
            await ws.send_json({"type": "error", "error": "Economy unavailable"})
            await ws.close()
            return ws
        pid = None
        try:
            first = await ws.receive_json()
            if first.get("type") != "join":
                await ws.close()
                return ws
            auth = await self._poker_auth(request, first)
            if not auth:
                await ws.send_json({"type": "error", "error": "Auth failed"})
                await ws.close()
                return ws
            uid, name = auth
            raw_cos = first.get("cosmetics") or {}
            cosmetics = {
                "bodyColor": str(raw_cos.get("bodyColor", "#0f1e38"))[:20],
                "hat": str(raw_cos["hat"])[:20] if raw_cos.get("hat") else None,
            }

            async with self.th_lock:
                room = self.th_room
                existing = (
                    await self._mp_reconnect(room["conns"], uid, ws)
                    if room is not None
                    else None
                )
                if existing is not None:
                    pid = existing
                    await self._th_broadcast()
                else:
                    self._th_seat_seq += 1
                    pid = f"th{self._th_seat_seq}"
                    if room is None:
                        room = {
                            "conns": {},
                            "seats": {},
                            "seat_seq": 0,
                            "host_pid": pid,
                            "playback": {
                                "source_type": None,
                                "source_id": None,
                                "is_playing": False,
                                "position_seconds": 0.0,
                                "last_updated_server_ts": 0.0,
                                "playback_rate": 1.0,
                            },
                            "emotes": [],
                            "emote_cooldown": {},
                        }
                        self.th_room = room
                    seat_idx = room["seat_seq"]
                    room["seat_seq"] += 1
                    room["seats"][pid] = {
                        "uid": uid,
                        "name": name,
                        "seat_idx": seat_idx,
                        "cosmetics": cosmetics,
                    }
                    room["conns"][pid] = {"ws": ws, "uid": uid, "name": name}
                    await self._th_broadcast()

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = msg.json()
                except Exception:
                    continue
                mtype = data.get("type")
                async with self.th_lock:
                    room = self.th_room
                    if room is None:
                        break

                    if mtype == "set_source" and pid == room["host_pid"]:
                        src_type = data.get("source_type")
                        src_id = data.get("source_id")
                        if src_type in ("youtube", "direct") and isinstance(src_id, str) and src_id:
                            room["playback"] = {
                                "source_type": src_type,
                                "source_id": src_id[:200],
                                "is_playing": False,
                                "position_seconds": 0.0,
                                "last_updated_server_ts": time.time(),
                                "playback_rate": 1.0,
                            }

                    elif mtype == "play" and pid == room["host_pid"]:
                        pos = float(data.get("position", room["playback"]["position_seconds"]))
                        room["playback"]["position_seconds"] = max(0.0, pos)
                        room["playback"]["is_playing"] = True
                        room["playback"]["last_updated_server_ts"] = time.time()

                    elif mtype == "pause" and pid == room["host_pid"]:
                        pos = float(data.get("position", room["playback"]["position_seconds"]))
                        room["playback"]["position_seconds"] = max(0.0, pos)
                        room["playback"]["is_playing"] = False
                        room["playback"]["last_updated_server_ts"] = time.time()

                    elif mtype == "seek" and pid == room["host_pid"]:
                        pos = float(data.get("position", 0.0))
                        room["playback"]["position_seconds"] = max(0.0, pos)
                        room["playback"]["last_updated_server_ts"] = time.time()

                    elif mtype == "emote":
                        emote = str(data.get("emote", ""))[:10]
                        now = time.time()
                        if emote and now - room["emote_cooldown"].get(uid, 0.0) >= 2.0:
                            room["emote_cooldown"][uid] = now
                            event = {
                                "pid": pid,
                                "emote": emote,
                                "id": f"{pid}_{int(now * 1000) % 1_000_000}",
                                "ts": now,
                            }
                            room["emotes"].append(event)
                            if len(room["emotes"]) > 50:
                                room["emotes"] = room["emotes"][-50:]

                    elif mtype == "set_cosmetics":
                        seat = room["seats"].get(pid)
                        if seat:
                            raw = data.get("cosmetics") or {}
                            seat["cosmetics"] = {
                                "bodyColor": str(raw.get("bodyColor", seat["cosmetics"].get("bodyColor", "#0f1e38")))[:20],
                                "hat": str(raw["hat"])[:20] if raw.get("hat") else None,
                            }

                    elif mtype == "leave":
                        break

                    await self._th_broadcast()

        except Exception:
            logger.exception("Theater WS error")

        finally:
            if pid is not None:
                async with self.th_lock:
                    room = self.th_room
                    if room is not None and self._mp_conn_owned(room["conns"], pid, ws):
                        room["conns"].pop(pid, None)
                        room["seats"].pop(pid, None)
                        if not room["conns"]:
                            self.th_room = None
                        else:
                            # Hand the host role to the lowest seat_idx remaining
                            if room["host_pid"] == pid and room["seats"]:
                                room["host_pid"] = min(
                                    room["seats"],
                                    key=lambda k: room["seats"][k]["seat_idx"],
                                )
                            await self._th_broadcast()
        return ws


async def setup(bot):
    await bot.add_cog(ActivityAPI(bot))
