# utils/overwatch_api.py
# Async API client for the OverFast API with in-memory TTL caching.

import asyncio
import logging
import time
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)

BASE_URL = "https://overfast-api.tekrop.fr"

# Cache TTLs (seconds) — match the API's own cache durations
TTL_STATIC = 86_400    # 24 h  — heroes, roles, gamemodes, maps
TTL_STATS  = 3_600     # 1 h   — hero pick/win rate stats
TTL_PLAYER = 600       # 10 m  — player data
TTL_SEARCH = 300       # 5 m   — player search results


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class OverwatchAPIError(Exception):
    """Generic API error."""


class PlayerNotFoundError(OverwatchAPIError):
    """Player was not found (404)."""


class RateLimitError(OverwatchAPIError):
    """We have been rate-limited (429)."""


class BlizzardUnavailableError(OverwatchAPIError):
    """Blizzard upstream is down (503/504)."""


# ---------------------------------------------------------------------------
# TTL Cache
# ---------------------------------------------------------------------------

class TTLCache:
    """Minimal in-memory TTL cache keyed by strings.

    Each entry stores (expires_at_mono, fetched_at_epoch, data) so callers
    can display how old the cached data is.
    """

    __slots__ = ("_store",)

    def __init__(self):
        # key -> (expires_at_monotonic, fetched_at_epoch, data)
        self._store: dict[str, tuple[float, float, Any]] = {}

    def get(self, key: str) -> Any | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires, _fetched, data = entry
        if time.monotonic() < expires:
            return data
        del self._store[key]
        return None

    def get_with_age(self, key: str) -> tuple[Any | None, float | None]:
        """Return (data, age_seconds) or (None, None) on miss/expiry."""
        entry = self._store.get(key)
        if entry is None:
            return None, None
        expires, fetched, data = entry
        if time.monotonic() < expires:
            age = time.time() - fetched
            return data, age
        del self._store[key]
        return None, None

    def set(self, key: str, data: Any, ttl: float):
        self._store[key] = (time.monotonic() + ttl, time.time(), data)

    def invalidate(self, key: str):
        self._store.pop(key, None)

    def clear(self):
        self._store.clear()


# ---------------------------------------------------------------------------
# API Client
# ---------------------------------------------------------------------------

class OverwatchAPI:
    """Thin async wrapper around the OverFast REST API."""

    def __init__(self, session: aiohttp.ClientSession | None = None):
        self._session = session
        self._owns_session = session is None
        self._cache = TTLCache()

    async def _ensure_session(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True

    async def close(self):
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()

    # -- internal request helper ------------------------------------------

    async def _get(self, path: str, *, params: dict | None = None,
                   cache_key: str | None = None, ttl: float = TTL_STATIC) -> Any:
        """Perform a cached GET request.  Raises on HTTP errors."""
        if cache_key:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

        await self._ensure_session()
        url = f"{BASE_URL}{path}"
        try:
            async with self._session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if cache_key:
                        self._cache.set(cache_key, data, ttl)
                    return data
                if resp.status == 404:
                    raise PlayerNotFoundError(f"Not found: {path}")
                if resp.status == 429:
                    raise RateLimitError("OverFast API rate limit exceeded. Try again in a few seconds.")
                if resp.status in (503, 504):
                    raise BlizzardUnavailableError(
                        "Blizzard servers are not responding. Try again later.")
                if resp.status == 422:
                    body = await resp.text()
                    raise OverwatchAPIError(f"Validation error: {body}")
                raise OverwatchAPIError(f"HTTP {resp.status} from OverFast API")
        except asyncio.TimeoutError:
            raise OverwatchAPIError("Request to OverFast API timed out. Try again later.")
        except aiohttp.ClientError as exc:
            raise OverwatchAPIError(f"Connection error: {exc}")

    def get_cache_age(self, cache_key: str) -> float | None:
        """Return the age in seconds of a cached entry, or None if not cached."""
        _, age = self._cache.get_with_age(cache_key)
        return age

    # -- public endpoints -------------------------------------------------

    async def get_heroes(self, *, role: str | None = None) -> list[dict]:
        params: dict[str, str] = {}
        if role:
            params["role"] = role
        ck = f"heroes:{role or 'all'}"
        return await self._get("/heroes", params=params or None, cache_key=ck, ttl=TTL_STATIC)

    async def get_hero(self, key: str) -> dict:
        ck = f"hero:{key}"
        return await self._get(f"/heroes/{key}", cache_key=ck, ttl=TTL_STATIC)

    async def get_hero_stats(
        self,
        platform: str,
        gamemode: str,
        region: str,
        *,
        role: str | None = None,
        competitive_division: str | None = None,
    ) -> list[dict]:
        params: dict[str, str] = {
            "platform": platform,
            "gamemode": gamemode,
            "region": region,
        }
        if role:
            params["role"] = role
        if competitive_division:
            params["competitive_division"] = competitive_division
        ck = f"hero_stats:{platform}:{gamemode}:{region}:{role}:{competitive_division}"
        return await self._get("/heroes/stats", params=params, cache_key=ck, ttl=TTL_STATS)

    async def get_roles(self) -> list[dict]:
        return await self._get("/roles", cache_key="roles", ttl=TTL_STATIC)

    async def get_gamemodes(self) -> list[dict]:
        return await self._get("/gamemodes", cache_key="gamemodes", ttl=TTL_STATIC)

    async def get_maps(self, *, gamemode: str | None = None) -> list[dict]:
        params = {"gamemode": gamemode} if gamemode else None
        ck = f"maps:{gamemode or 'all'}"
        return await self._get("/maps", params=params, cache_key=ck, ttl=TTL_STATIC)

    async def search_players(self, name: str, *, limit: int = 20) -> dict:
        params = {"name": name, "limit": str(limit)}
        ck = f"player_search:{name.lower()}:{limit}"
        return await self._get("/players", params=params, cache_key=ck, ttl=TTL_SEARCH)

    async def get_player_summary(self, player_id: str) -> dict:
        ck = f"player_summary:{player_id}"
        return await self._get(f"/players/{player_id}/summary", cache_key=ck, ttl=TTL_PLAYER)

    async def get_player_stats_summary(
        self, player_id: str, *, gamemode: str | None = None, platform: str | None = None
    ) -> dict:
        params: dict[str, str] = {}
        if gamemode:
            params["gamemode"] = gamemode
        if platform:
            params["platform"] = platform
        ck = f"player_stats_summary:{player_id}:{gamemode}:{platform}"
        return await self._get(
            f"/players/{player_id}/stats/summary",
            params=params or None, cache_key=ck, ttl=TTL_PLAYER,
        )

    async def get_player_career(
        self, player_id: str, gamemode: str, *, platform: str | None = None, hero: str | None = None
    ) -> dict:
        params: dict[str, str] = {"gamemode": gamemode}
        if platform:
            params["platform"] = platform
        if hero:
            params["hero"] = hero
        ck = f"player_career:{player_id}:{gamemode}:{platform}:{hero}"
        return await self._get(
            f"/players/{player_id}/stats/career",
            params=params, cache_key=ck, ttl=TTL_PLAYER,
        )
