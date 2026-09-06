# utils/fortnite_api.py
# Async API client for Fortnite-API.com (https://fortnite-api.com) with in-memory
# TTL caching. Powers the Discord Activity's Fortnite screen (item shop, news,
# map) and the cosmetics quiz. Everything we use is keyless; only the player
# stats endpoint (not used here) would need a key.
#
# Reuses the TTLCache + error hierarchy from utils.overwatch_api so the two
# integrations share one cache implementation and error-handling contract.

import logging

import aiohttp

from utils.overwatch_api import (
    TTLCache,
    OverwatchAPIError as FortniteAPIError,  # generic upstream failure
    BlizzardUnavailableError,               # reused for 503/504 upstream-down
)

logger = logging.getLogger(__name__)

BASE_URL = "https://fortnite-api.com"

# Cache TTLs (seconds).
TTL_SHOP = 3_600        # 1 h   — shop rotates at 00:00 UTC; an hour is plenty fresh
TTL_NEWS = 1_800        # 30 m
TTL_MAP = 21_600        # 6 h   — changes on patches
TTL_COSMETICS = 43_200  # 12 h  — large catalog, changes on patches only


class FortniteAPI:
    """Thin async wrapper around the free Fortnite-API.com REST API."""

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
                   cache_key: str | None = None, ttl: float = TTL_SHOP):
        """Perform a cached GET request. Raises on HTTP errors."""
        if cache_key:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

        await self._ensure_session()
        url = f"{BASE_URL}{path}"
        try:
            async with self._session.get(url, params=params,
                                         timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    # Fortnite-API.com wraps results in {"status":200,"data":{...}}.
                    data = payload.get("data", payload) if isinstance(payload, dict) else payload
                    if cache_key:
                        self._cache.set(cache_key, data, ttl)
                    return data
                if resp.status in (503, 504):
                    raise BlizzardUnavailableError("Fortnite-API.com is not responding. Try again later.")
                raise FortniteAPIError(f"HTTP {resp.status} from Fortnite-API.com")
        except TimeoutError:
            # asyncio.TimeoutError is an alias for the builtin since Python 3.11.
            raise FortniteAPIError("Request to Fortnite-API.com timed out. Try again later.")
        except aiohttp.ClientError as exc:
            raise FortniteAPIError(f"Connection error: {exc}")

    # -- public endpoints -------------------------------------------------

    async def get_shop(self) -> dict:
        """Current daily/featured item shop (rotates 00:00 UTC)."""
        return await self._get("/v2/shop", cache_key="fn:shop", ttl=TTL_SHOP)

    async def get_news(self) -> dict:
        """Battle Royale / STW news (motd cards)."""
        return await self._get("/v2/news", cache_key="fn:news", ttl=TTL_NEWS)

    async def get_map(self) -> dict:
        """Current map image (with POI labels) + POI list."""
        return await self._get("/v1/map", cache_key="fn:map", ttl=TTL_MAP)

    async def _get_outfit_pool(self) -> list[dict]:
        """Fetch the full BR cosmetics catalog once, then keep only a slim list
        of outfits that have an icon — enough for a 'name this skin' quiz. The
        full payload is huge (>10MB), so we never expose it; we cache only the
        trimmed list."""
        cached = self._cache.get("fn:quiz_outfits")
        if cached is not None:
            return cached
        data = await self._get("/v2/cosmetics/br")  # uncached full pull
        items = data if isinstance(data, list) else data.get("items", data) if isinstance(data, dict) else []
        slim: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            if (it.get("type") or {}).get("value") != "outfit":
                continue
            icon = (it.get("images") or {}).get("icon")
            if not icon:
                continue
            intro = it.get("introduction") or {}
            slim.append({
                "name": it.get("name"),
                "icon": icon,
                "rarity": (it.get("rarity") or {}).get("displayValue"),
                "chapter": intro.get("chapter"),
                "season": intro.get("season"),
            })
        # de-dup by name so multiple-choice options can't collide
        seen, deduped = set(), []
        for o in slim:
            if o["name"] and o["name"] not in seen:
                seen.add(o["name"])
                deduped.append(o)
        self._cache.set("fn:quiz_outfits", deduped, TTL_COSMETICS)
        return deduped

    async def get_quiz_outfits(self) -> list[dict]:
        """Slim, cached outfit list for the cosmetics quiz."""
        return await self._get_outfit_pool()
