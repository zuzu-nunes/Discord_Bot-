"""Tests for OverwatchAPI error handling and caching."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from utils.overwatch_api import (
    BlizzardUnavailableError,
    OverwatchAPI,
    OverwatchAPIError,
    PlayerNotFoundError,
    RateLimitError,
)


# ---------------------------------------------------------------------------
# Helpers — build a mock session whose .get() returns a context manager
# ---------------------------------------------------------------------------

def _mock_response(status: int, json_data=None, text_data=""):
    """Return a mock aiohttp response with the given status."""
    resp = AsyncMock()
    resp.status = status
    resp.json = AsyncMock(return_value=json_data)
    resp.text = AsyncMock(return_value=text_data)
    return resp


def _mock_session(response):
    """Return a mock ClientSession whose .get() yields *response*."""
    session = MagicMock(spec=aiohttp.ClientSession)
    session.closed = False

    ctx = AsyncMock()
    ctx.__aenter__ = AsyncMock(return_value=response)
    ctx.__aexit__ = AsyncMock(return_value=False)
    session.get = MagicMock(return_value=ctx)
    return session


def _mock_session_raising(exc):
    """Return a mock session whose .get() raises *exc* as a context manager."""
    session = MagicMock(spec=aiohttp.ClientSession)
    session.closed = False

    ctx = AsyncMock()
    ctx.__aenter__ = AsyncMock(side_effect=exc)
    ctx.__aexit__ = AsyncMock(return_value=False)
    session.get = MagicMock(return_value=ctx)
    return session


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestTimeoutError:
    async def test_timeout_raises_overwatch_api_error(self):
        session = _mock_session_raising(asyncio.TimeoutError())
        api = OverwatchAPI(session=session)

        with pytest.raises(OverwatchAPIError, match="timed out"):
            await api._get("/heroes")


class TestConnectionError:
    async def test_client_error_raises_overwatch_api_error(self):
        session = _mock_session_raising(aiohttp.ClientError("connection refused"))
        api = OverwatchAPI(session=session)

        with pytest.raises(OverwatchAPIError, match="Connection error"):
            await api._get("/heroes")


class TestHTTP404:
    async def test_404_raises_player_not_found(self):
        resp = _mock_response(404)
        session = _mock_session(resp)
        api = OverwatchAPI(session=session)

        with pytest.raises(PlayerNotFoundError, match="Not found"):
            await api._get("/players/Missing-0000/summary")


class TestHTTP429:
    async def test_429_raises_rate_limit_error(self):
        resp = _mock_response(429)
        session = _mock_session(resp)
        api = OverwatchAPI(session=session)

        with pytest.raises(RateLimitError, match="rate limit"):
            await api._get("/heroes")


class TestHTTP503:
    async def test_503_raises_blizzard_unavailable(self):
        resp = _mock_response(503)
        session = _mock_session(resp)
        api = OverwatchAPI(session=session)

        with pytest.raises(BlizzardUnavailableError, match="Blizzard"):
            await api._get("/heroes")

    async def test_504_raises_blizzard_unavailable(self):
        resp = _mock_response(504)
        session = _mock_session(resp)
        api = OverwatchAPI(session=session)

        with pytest.raises(BlizzardUnavailableError, match="Blizzard"):
            await api._get("/heroes")


class TestCachingOnSuccess:
    async def test_200_caches_result(self):
        payload = [{"key": "ana", "name": "Ana"}]
        resp = _mock_response(200, json_data=payload)
        session = _mock_session(resp)
        api = OverwatchAPI(session=session)

        result = await api._get("/heroes", cache_key="heroes:all", ttl=300)

        assert result == payload
        # Verify the cache now holds the data
        assert api._cache.get("heroes:all") == payload

    async def test_200_without_cache_key_does_not_cache(self):
        payload = {"ok": True}
        resp = _mock_response(200, json_data=payload)
        session = _mock_session(resp)
        api = OverwatchAPI(session=session)

        result = await api._get("/heroes")

        assert result == payload
        # Nothing should be in the cache
        assert api._cache._store == {}


class TestCacheHit:
    async def test_cache_hit_returns_without_request(self):
        payload = [{"key": "tracer", "name": "Tracer"}]
        resp = _mock_response(200, json_data=payload)
        session = _mock_session(resp)
        api = OverwatchAPI(session=session)

        # Prime the cache
        first = await api._get("/heroes", cache_key="heroes:all", ttl=300)
        assert first == payload
        assert session.get.call_count == 1

        # Second call should hit cache — no new request
        second = await api._get("/heroes", cache_key="heroes:all", ttl=300)
        assert second == payload
        assert session.get.call_count == 1  # still 1
