"""Per-user memory store for the assistant, backed by Mem0 + local Ollama.

All configuration lives here — override via environment variables.
Required: `ollama pull nomic-embed-text` on the Ollama host for the embedder.

Two layers of memory:
  - In-session history: a per-user deque of recent turns, kept in RAM only.
    Primary source of short-term context. Lost on bot restart (intentional).
  - Long-term Mem0: fact extraction + ChromaDB vector store, persists across
    sessions. Only the user's messages are stored — not assistant replies —
    to prevent bot speech from being extracted as user facts.
"""

import asyncio
import logging
import os
from collections import deque

logger = logging.getLogger(__name__)

# ── Config — single source of truth for all Mem0/Ollama settings ─────────────
_OLLAMA_HOST: str = os.getenv("OLLAMA_HOST", "http://localhost:11434")

# Cascades: OLLAMA_MEMORY_MODEL → OLLAMA_MODEL → hardcoded fallback.
# Sharing the chat model keeps fact-extraction quality consistent with the
# persona and avoids loading a second model.
_LLM_MODEL: str = os.getenv(
    "OLLAMA_MEMORY_MODEL",
    os.getenv("OLLAMA_MODEL", "hermes3:8b"),
)
_EMBED_MODEL: str = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
_MEMORY_PATH: str = os.getenv("ASSISTANT_MEMORY_PATH", "data/assistant_memory")

_MEMORY_TOP_K: int = 6          # long-term memories injected per response
_MEMORY_MAX_CHARS: int = 1200   # hard cap on injected memory string length

_AGENT_ID: str = "professor_spanks"   # agent-scoped namespace for skills
_SKILLS_TOP_K: int = 3                # skills injected per response
_SKILLS_MAX_CHARS: int = 500          # hard cap on injected skills string length

# In-session history window (10 messages = 5 user/assistant exchanges).
# Gives the model conversational continuity without blowing the context budget.
_MAX_HISTORY_MESSAGES: int = 10

# Channel history: how many recent messages to pull, and approximate token ceiling.
# ~4 chars/token estimate; 600 token budget keeps channel history well under num_ctx.
_CHANNEL_HISTORY_LIMIT: int = 12
_CHANNEL_HISTORY_TOKEN_BUDGET: int = 600
_CHARS_PER_TOKEN: int = 4

_MEM0_CONFIG: dict = {
    "llm": {
        "provider": "ollama",
        "config": {
            "model": _LLM_MODEL,
            "ollama_base_url": _OLLAMA_HOST,
        },
    },
    "embedder": {
        "provider": "ollama",
        "config": {
            "model": _EMBED_MODEL,
            "ollama_base_url": _OLLAMA_HOST,
        },
    },
    "vector_store": {
        "provider": "chroma",
        "config": {
            "collection_name": "discord_assistant",
            "path": _MEMORY_PATH,
        },
    },
}


class AssistantMemory:
    """Two-layer memory: in-session history deque + Mem0-backed long-term store.

    All Mem0 keys are scoped by Discord user_id (cast to str).  The underlying
    Memory object is lazily initialised on first use so bot startup doesn't
    fail if mem0ai/chromadb isn't installed yet.
    """

    def __init__(self) -> None:
        self._mem = None
        self._history: dict[str, deque] = {}

    def _get_mem(self):
        if self._mem is None:
            from mem0 import Memory  # lazy — won't crash at import if mem0 absent
            os.makedirs(_MEMORY_PATH, exist_ok=True)
            self._mem = Memory.from_config(_MEM0_CONFIG)
        return self._mem

    def _user_deque(self, user_id: int) -> deque:
        uid = str(user_id)
        if uid not in self._history:
            self._history[uid] = deque(maxlen=_MAX_HISTORY_MESSAGES)
        return self._history[uid]

    # ── In-session history ────────────────────────────────────────────────────

    def append_turn(self, user_id: int, user_text: str, reply: str) -> None:
        """Record one exchange into the in-session history deque."""
        h = self._user_deque(user_id)
        h.append({"role": "user", "content": user_text})
        h.append({"role": "assistant", "content": reply})

    def get_history(self, user_id: int) -> list[dict]:
        """Return recent conversation turns as a messages list (oldest first)."""
        return list(self._user_deque(user_id))

    def clear_history(self, user_id: int) -> None:
        """Clear in-session history for *user_id*."""
        uid = str(user_id)
        if uid in self._history:
            self._history[uid].clear()

    # ── Mem0 long-term memory ─────────────────────────────────────────────────

    @staticmethod
    def _format_memories(items: list[dict], context: str = "chat") -> str:
        """Format raw Mem0 result items into a structured context block.

        *context* is "roast" or "chat" — changes the framing header so the
        model is explicitly told how to use the information.
        """
        facts = [r["memory"] for r in items if r.get("memory")]
        if not facts:
            return ""
        if context == "roast":
            header = "Ammunition — specific things you know about them (use these, don't ignore them):"
        else:
            header = "What you know about this person from past conversations:"
        lines = "\n".join(f"  • {f}" for f in facts)
        return f"\n{header}\n{lines}"

    async def search(
        self,
        user_id: int,
        query: str,
        limit: int = _MEMORY_TOP_K,
        context: str = "chat",
    ) -> str:
        """Return a structured string of memories relevant to *query* for this user.

        *context* is passed to _format_memories to frame the block appropriately
        for roast vs. chat use. Returns an empty string on no results or error.
        """
        uid = str(user_id)
        try:
            raw = await asyncio.to_thread(
                self._get_mem().search, query, filters={"user_id": uid}, top_k=limit
            )
            items = raw if isinstance(raw, list) else raw.get("results", [])
            result = self._format_memories(items, context=context)
            return result[:_MEMORY_MAX_CHARS]
        except Exception:
            logger.warning("Memory search failed for user %s", user_id, exc_info=True)
            return ""

    @staticmethod
    async def get_channel_history(
        channel,
        bot_id: int,
        token_budget: int = _CHANNEL_HISTORY_TOKEN_BUDGET,
        limit: int = _CHANNEL_HISTORY_LIMIT,
    ) -> str:
        """Fetch recent channel messages and return a formatted context block.

        Filters out bot messages. Respects *token_budget* (estimated as
        chars / _CHARS_PER_TOKEN). Returns an empty string if the channel
        doesn't support history or on error.
        """
        try:
            messages = []
            async for msg in channel.history(limit=limit):
                if msg.author.bot:
                    continue
                messages.append(msg)
            if not messages:
                return ""
            # history() returns newest-first; reverse for chronological order.
            messages.reverse()
            char_budget = token_budget * _CHARS_PER_TOKEN
            lines: list[str] = []
            used = 0
            for msg in messages:
                line = f"[{msg.author.display_name}]: {msg.content}"
                if used + len(line) > char_budget:
                    break
                lines.append(line)
                used += len(line)
            if not lines:
                return ""
            block = "\n".join(lines)
            return f"\nRecent channel conversation (read this for context):\n{block}"
        except Exception:
            logger.warning("Channel history fetch failed", exc_info=True)
            return ""

    async def store(self, user_id: int, messages: list[dict]) -> None:
        """Store messages under *user_id* for long-term memory extraction.

        Pass only the user's message(s), not the assistant reply, to prevent
        bot speech from being extracted and attributed as user facts.
        """
        uid = str(user_id)
        try:
            await asyncio.to_thread(self._get_mem().add, messages, user_id=uid)
        except Exception:
            logger.warning("Memory store failed for user %s", user_id, exc_info=True)

    async def search_skills(self, query: str) -> str:
        """Return relevant behavioral skills for this query.

        Searches the agent-scoped namespace (not per-user).
        Returns empty string when no skills exist or on error.
        """
        try:
            raw = await asyncio.to_thread(
                self._get_mem().search, query,
                filters={"agent_id": _AGENT_ID},
                top_k=_SKILLS_TOP_K,
            )
            items = raw if isinstance(raw, list) else raw.get("results", [])
            result = "\n".join(f"- {r['memory']}" for r in items if r.get("memory"))
            return result[:_SKILLS_MAX_CHARS]
        except Exception:
            logger.warning("Skills search failed", exc_info=True)
            return ""

    async def teach_skill(self, skill_text: str) -> None:
        """Store a behavioral instruction verbatim under the agent namespace."""
        try:
            await asyncio.to_thread(
                self._get_mem().add,
                [{"role": "user", "content": skill_text}],
                agent_id=_AGENT_ID,
                infer=False,
            )
        except Exception:
            logger.warning("Skill storage failed", exc_info=True)
            raise

    async def list_skills(self) -> list[tuple[str, str]]:
        """Return all stored skills as (id, text) tuples."""
        try:
            raw = await asyncio.to_thread(
                self._get_mem().get_all,
                filters={"agent_id": _AGENT_ID},
                top_k=50,
            )
            items = raw if isinstance(raw, list) else raw.get("results", [])
            return [(r["id"], r["memory"]) for r in items if r.get("memory")]
        except Exception:
            logger.warning("Skills list failed", exc_info=True)
            return []

    async def forget_skill(self, skill_id: str) -> None:
        """Delete a specific skill by its mem0 ID."""
        try:
            await asyncio.to_thread(self._get_mem().delete, skill_id)
        except Exception:
            logger.warning("Skill delete failed for %s", skill_id, exc_info=True)
            raise

    async def delete_all(self, user_id: int) -> None:
        """Wipe all memories and session history for *user_id*."""
        self.clear_history(user_id)
        uid = str(user_id)
        try:
            await asyncio.to_thread(self._get_mem().delete_all, user_id=uid)
        except Exception:
            logger.warning("Memory delete failed for user %s", user_id, exc_info=True)
