# utils/steam_api.py
# Async Steam Web API client (vanity resolution, profile summary, owned games)
# with in-memory TTL caching. Powers the Custom Wheel "shared games" feature and
# the !steam link command. Requires the STEAM_API_KEY env var; everything degrades
# gracefully (raising SteamNotConfigured) when it's absent.

import asyncio
import logging
import os
import re
import time
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)

STEAM_API_BASE = "https://api.steampowered.com"

TTL_VANITY = 86_400   # 24 h — vanity → id64 never really changes
TTL_SUMMARY = 600     # 10 m — persona name / avatar / visibility
TTL_OWNED = 1_800     # 30 m — owned-games library

_STEAMID64_RE = re.compile(r"^\d{17}$")
_PROFILES_RE = re.compile(r"steamcommunity\.com/profiles/(\d{17})")
_VANITY_RE = re.compile(r"steamcommunity\.com/id/([^/\s?#]+)")


class SteamAPIError(Exception):
    """Generic Steam API error."""


class SteamNotConfigured(SteamAPIError):
    """STEAM_API_KEY is not set — the feature is disabled."""


class SteamNotFound(SteamAPIError):
    """No Steam profile matched the given id / vanity name."""


class TTLCache:
    """Minimal in-memory TTL cache keyed by strings (mirrors overwatch_api)."""

    __slots__ = ("_store",)

    def __init__(self):
        self._store: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires, data = entry
        if time.monotonic() < expires:
            return data
        del self._store[key]
        return None

    def set(self, key: str, data: Any, ttl: float):
        self._store[key] = (time.monotonic() + ttl, data)

    def invalidate(self, key: str):
        self._store.pop(key, None)


class SteamAPI:
    """Thin async wrapper around the Steam Web API."""

    def __init__(self, api_key: str | None = None, session: aiohttp.ClientSession | None = None):
        self._api_key = api_key if api_key is not None else os.getenv("STEAM_API_KEY")
        self._session = session
        self._owns_session = session is None
        self._cache = TTLCache()

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    async def _ensure_session(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True

    async def close(self):
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()

    # -- internal request helper ------------------------------------------
    async def _get(self, path: str, params: dict, *, cache_key: str | None = None,
                   ttl: float = TTL_SUMMARY) -> Any:
        if not self._api_key:
            raise SteamNotConfigured("Steam integration is not configured on this server.")
        if cache_key:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached
        await self._ensure_session()
        q = dict(params)
        q["key"] = self._api_key
        url = f"{STEAM_API_BASE}{path}"
        try:
            async with self._session.get(url, params=q, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if cache_key:
                        self._cache.set(cache_key, data, ttl)
                    return data
                if resp.status in (401, 403):
                    raise SteamAPIError("Steam rejected the API key.")
                if resp.status == 429:
                    raise SteamAPIError("Steam API rate limit hit — try again shortly.")
                raise SteamAPIError(f"HTTP {resp.status} from the Steam API.")
        except asyncio.TimeoutError:
            raise SteamAPIError("The Steam API timed out. Try again later.")
        except aiohttp.ClientError as exc:
            raise SteamAPIError(f"Connection error talking to Steam: {exc}")

    # -- input parsing -----------------------------------------------------
    @staticmethod
    def parse_input(raw: str) -> tuple[str, str]:
        """Classify a user-supplied value → ("id64", id) or ("vanity", name).
        Accepts a raw SteamID64, a steamcommunity.com profile/id URL, or a bare
        vanity name."""
        s = (raw or "").strip()
        m = _PROFILES_RE.search(s)
        if m:
            return ("id64", m.group(1))
        m = _VANITY_RE.search(s)
        if m:
            return ("vanity", m.group(1))
        if _STEAMID64_RE.match(s):
            return ("id64", s)
        return ("vanity", s)

    async def resolve(self, raw: str) -> str:
        """Resolve any accepted input to a SteamID64, hitting ResolveVanityURL
        only when needed. Raises SteamNotFound if no profile matches."""
        kind, val = self.parse_input(raw)
        if kind == "id64":
            return val
        data = await self._get(
            "/ISteamUser/ResolveVanityURL/v1/", {"vanityurl": val},
            cache_key=f"vanity:{val.lower()}", ttl=TTL_VANITY,
        )
        resp = (data or {}).get("response") or {}
        if resp.get("success") == 1 and resp.get("steamid"):
            return str(resp["steamid"])
        raise SteamNotFound(f"No Steam profile found for “{val}”.")

    async def get_summary(self, steamid64: str) -> dict:
        """Persona name / avatar / public-visibility for a SteamID64."""
        data = await self._get(
            "/ISteamUser/GetPlayerSummaries/v2/", {"steamids": steamid64},
            cache_key=f"sum:{steamid64}", ttl=TTL_SUMMARY,
        )
        players = (((data or {}).get("response") or {}).get("players") or [])
        if not players:
            raise SteamNotFound("That Steam profile doesn't exist.")
        p = players[0]
        return {
            "steamid": str(p.get("steamid") or steamid64),
            "name": p.get("personaname") or "Unknown",
            "avatar": p.get("avatarfull") or "",
            "url": p.get("profileurl") or "",
            "public": p.get("communityvisibilitystate") == 3,
        }

    async def get_owned_games(self, steamid64: str) -> list[dict]:
        """List of {appid, name} the player owns. Returns [] for a private
        library / no games (the API returns an empty response for private)."""
        data = await self._get(
            "/IPlayerService/GetOwnedGames/v1/",
            {"steamid": steamid64, "include_appinfo": 1, "include_played_free_games": 1},
            cache_key=f"owned:{steamid64}", ttl=TTL_OWNED,
        )
        games = ((data or {}).get("response") or {}).get("games")
        if not games:
            return []
        return [{"appid": int(g["appid"]), "name": g.get("name", "")}
                for g in games if g.get("appid") is not None and g.get("name")]
