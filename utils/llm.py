"""Local LLM abstraction layer for quest and trivia generation via Ollama."""

import asyncio
import json
import logging
import os
import re

import aiohttp
from ollama import AsyncClient

logger = logging.getLogger(__name__)

# Default Ollama host — override with OLLAMA_HOST env var or pass host= to client
_DEFAULT_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
_DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")

# Timeout for LLM generation calls (seconds).  Model loading on first call
# can take 60-90 s on modest hardware; give generous headroom.
_GENERATE_TIMEOUT = 300  # 5 minutes

# Required top-level keys inside the quest_id object returned by the LLM
_REQUIRED_QUEST_KEYS = {"title", "nodes"}
# Required keys in every node
_REQUIRED_NODE_KEYS = {"text", "choices"}


async def check_ollama_health(host: str | None = None) -> bool:
    """Return True if the Ollama server is reachable (GET /api/tags responds)."""
    url = (host or _DEFAULT_HOST).rstrip("/") + "/api/tags"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                return resp.status == 200
    except Exception:
        return False


async def check_model_loaded(
    host: str | None = None,
    model: str | None = None,
) -> bool | None:
    """Check whether the model is currently loaded in Ollama memory.

    Returns True if loaded, False if not loaded but server is up, or None if
    the server is unreachable.  Uses GET /api/ps which lists running models
    without triggering a load.
    """
    url = (host or _DEFAULT_HOST).rstrip("/") + "/api/ps"
    target = model or _DEFAULT_MODEL
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                for m in data.get("models", []):
                    if m.get("name", "").startswith(target.split(":")[0]):
                        return True
                return False
    except Exception:
        return None


async def load_model(
    host: str | None = None,
    model: str | None = None,
    keep_alive: str = "10m",
) -> bool:
    """Pre-load a model into Ollama memory without generating content.

    Sends a minimal chat request that triggers model loading and sets the
    keep_alive timer.  Returns True on success, False on failure.
    """
    client = AsyncClient(host=host or _DEFAULT_HOST)
    try:
        await asyncio.wait_for(
            client.chat(
                model=model or _DEFAULT_MODEL,
                messages=[{"role": "user", "content": "hi"}],
                keep_alive=keep_alive,
            ),
            timeout=_GENERATE_TIMEOUT,
        )
        logger.info("Model %s loaded with keep_alive=%s", model or _DEFAULT_MODEL, keep_alive)
        return True
    except Exception:
        logger.warning("Failed to load model %s", model or _DEFAULT_MODEL, exc_info=True)
        return False


def _validate_quest_structure(data: dict, quest_id: str) -> bool:
    """Validate that *data* has the expected quest JSON structure.

    Expected shape (matching the Gemini prompt schema)::

        {
          "<quest_id>": {
            "title": "...",
            "nodes": {
              "start": {
                "text": "...",
                "choices": [{"label": "...", "next_node": "..."}]
              },
              ...
            }
          }
        }

    Returns True if valid, False otherwise.
    """
    if quest_id not in data:
        logger.warning("LLM response missing quest_id key '%s'", quest_id)
        return False

    quest = data[quest_id]
    if not isinstance(quest, dict):
        logger.warning("Quest value is not a dict: %s", type(quest))
        return False

    missing = _REQUIRED_QUEST_KEYS - quest.keys()
    if missing:
        logger.warning("Quest missing required keys: %s", missing)
        return False

    nodes = quest.get("nodes")
    if not isinstance(nodes, dict) or "start" not in nodes:
        logger.warning("Quest nodes invalid or missing 'start' node")
        return False

    for node_name, node in nodes.items():
        if not isinstance(node, dict):
            logger.warning("Node '%s' is not a dict", node_name)
            return False
        node_missing = _REQUIRED_NODE_KEYS - node.keys()
        if node_missing:
            logger.warning("Node '%s' missing keys: %s", node_name, node_missing)
            return False
        if not isinstance(node["choices"], list):
            logger.warning("Node '%s' choices is not a list", node_name)
            return False

    return True


async def generate_quest_json(
    prompt: str,
    quest_id: str,
    host: str | None = None,
    model: str | None = None,
) -> dict | None:
    """Generate quest JSON via Ollama.

    Returns parsed dict on success.  On failure returns None and sets
    ``generate_quest_json.last_error`` to a short reason string for the caller
    to optionally surface to users.
    """
    generate_quest_json.last_error = None
    client = AsyncClient(host=host or _DEFAULT_HOST)
    try:
        response = await asyncio.wait_for(
            client.chat(
                model=model or _DEFAULT_MODEL,
                messages=[{"role": "user", "content": prompt}],
                format="json",
                options={
                    "temperature": 0.5,   # lower = more consistent JSON structure
                    "num_ctx": 4096,      # default 2048 is too small; prevents mid-JSON truncation
                    "num_predict": 1500,  # hard cap prevents runaway generation on confused output
                },
                keep_alive="30m",
            ),
            timeout=_GENERATE_TIMEOUT,
        )
        raw = response["message"]["content"]
        logger.debug("Ollama raw response (%d chars): %.500s", len(raw), raw)
        data = json.loads(raw)

        # Basic validation: must be a dict
        if not isinstance(data, dict):
            logger.warning("Ollama returned non-dict JSON: %s", type(data))
            generate_quest_json.last_error = "LLM returned invalid JSON structure"
            return None

        # Auto-fix: if the LLM used a different top-level key instead of the
        # exact quest_id, remap it.  The model frequently invents its own key.
        if quest_id not in data and len(data) == 1:
            actual_key = next(iter(data))
            actual_val = data[actual_key]
            if isinstance(actual_val, dict) and ("nodes" in actual_val or "title" in actual_val):
                logger.info("Remapping LLM top-level key '%s' -> '%s'", actual_key, quest_id)
                data[quest_id] = data.pop(actual_key)

        quest = data.get(quest_id, {})
        nodes = quest.get("nodes", {})

        # Auto-patch missing title — the LLM occasionally omits it.
        if isinstance(quest, dict) and "title" not in quest:
            logger.debug("Quest missing 'title'; defaulting to 'A New Adventure'")
            quest["title"] = "A New Adventure"

        # Auto-patch terminal nodes that are missing "choices" — the LLM often
        # omits it on ending nodes instead of writing "choices": [].
        for node_name, node in nodes.items():
            if isinstance(node, dict) and "choices" not in node:
                logger.debug("Node '%s' missing 'choices'; defaulting to []", node_name)
                node["choices"] = []

        # Auto-stub any next_node references that point to a non-existent node.
        # The LLM occasionally names a choice target differently from the node it defines.
        for node_name, node in list(nodes.items()):
            if not isinstance(node, dict):
                continue
            for choice in node.get("choices", []):
                target = choice.get("next_node")
                if target and target not in nodes:
                    logger.debug("Node '%s' references missing node '%s'; creating stub", node_name, target)
                    nodes[target] = {
                        "text": "Your path comes to an abrupt end. The adventure concludes here.",
                        "xp_reward": 300,
                        "item_reward": None,
                        "choices": [],
                    }

        # Structural validation against expected quest schema
        if not _validate_quest_structure(data, quest_id):
            logger.warning(
                "Ollama response failed quest structure validation. "
                "Top-level keys: %s, quest_id expected: '%s'",
                list(data.keys()), quest_id,
            )
            generate_quest_json.last_error = "LLM output failed structure validation — try again"
            return None

        return data
    except asyncio.TimeoutError:
        logger.error("Ollama quest generation timed out after %ss", _GENERATE_TIMEOUT)
        generate_quest_json.last_error = "Generation timed out (took longer than 5 minutes)"
        return None
    except json.JSONDecodeError as exc:
        logger.warning("Ollama returned non-JSON response: %s", exc)
        generate_quest_json.last_error = "LLM returned non-JSON text — try again"
        return None
    except Exception:
        logger.exception("Ollama quest generation failed")
        generate_quest_json.last_error = "Unexpected error communicating with Ollama"
        return None


_TRIVIA_SYSTEM_PROMPT = (
    "You are a trivia question generator. Generate exactly ONE trivia question.\n"
    "Rules:\n"
    "- Pick a random category from: Science, History, Geography, Pop Culture, Sports, "
    "Movies & TV, Music, Literature, Technology, Food & Drink, Animals, Mythology, "
    "World Events, Video Games, Art.\n"
    "- Vary the difficulty: easy, medium, or hard. Match difficulty to how obscure the question is.\n"
    "- The correct answer MUST be factually verifiable and unambiguous.\n"
    "- Generate plausible-sounding wrong answers that are definitively incorrect.\n"
    "- Keep the question and ALL answers concise (one sentence or a few words each).\n"
    "- Do NOT repeat common trivia clichés.\n"
    "\n"
    "Respond with ONLY a JSON object in this exact format (no extra text):\n"
    "{{\n"
    '  "question": "The trivia question text",\n'
    '  "correct_answer": "The correct answer",\n'
    '  "incorrect_answers": ["Wrong1", "Wrong2", "Wrong3"],\n'
    '  "category": "Category Name",\n'
    '  "difficulty": "easy"\n'
    "}}\n"
    "\n"
    "IMPORTANT: The number of incorrect_answers MUST be exactly {num_wrong}. "
    "This means the total number of answer options will be {num_total}.\n"
    "difficulty must be one of: easy, medium, hard."
)

_VALID_DIFFICULTIES = {"easy", "medium", "hard"}


def _validate_trivia_structure(data: dict) -> str | None:
    """Validate trivia JSON structure.  Returns None if valid, or an error string."""
    if not isinstance(data, dict):
        return "Response is not a JSON object"
    for key in ("question", "correct_answer", "incorrect_answers", "category", "difficulty"):
        if key not in data:
            return f"Missing required key: {key}"
    if not isinstance(data["question"], str) or not data["question"].strip():
        return "question must be a non-empty string"
    if not isinstance(data["correct_answer"], str) or not data["correct_answer"].strip():
        return "correct_answer must be a non-empty string"
    if not isinstance(data["incorrect_answers"], list):
        return "incorrect_answers must be a list"
    if not (3 <= len(data["incorrect_answers"]) <= 5):
        return f"incorrect_answers must have 3-5 entries, got {len(data['incorrect_answers'])}"
    for i, ans in enumerate(data["incorrect_answers"]):
        if not isinstance(ans, str) or not ans.strip():
            return f"incorrect_answers[{i}] must be a non-empty string"
    if data.get("difficulty") not in _VALID_DIFFICULTIES:
        return f"difficulty must be one of {_VALID_DIFFICULTIES}, got '{data.get('difficulty')}'"
    return None


async def generate_trivia_json(
    num_options: int = 4,
    host: str | None = None,
    model: str | None = None,
) -> dict | None:
    """Generate a trivia question via Ollama.

    *num_options* controls total answer count (4-6).  Returns a validated dict
    on success.  On failure returns None and sets
    ``generate_trivia_json.last_error`` to a short reason string.
    """
    generate_trivia_json.last_error = None
    num_options = max(4, min(6, num_options))
    num_wrong = num_options - 1

    prompt = _TRIVIA_SYSTEM_PROMPT.format(num_wrong=num_wrong, num_total=num_options)

    client = AsyncClient(host=host or _DEFAULT_HOST)
    try:
        response = await asyncio.wait_for(
            client.chat(
                model=model or _DEFAULT_MODEL,
                messages=[{"role": "user", "content": prompt}],
                format="json",
                options={"temperature": 0.9},
                keep_alive="30m",
            ),
            timeout=_GENERATE_TIMEOUT,
        )
        raw = response["message"]["content"]
        logger.debug("Ollama trivia raw response (%d chars): %.500s", len(raw), raw)
        data = json.loads(raw)

        # Validate structure
        err = _validate_trivia_structure(data)
        if err:
            logger.warning("Trivia validation failed: %s", err)
            generate_trivia_json.last_error = f"LLM output failed validation — {err}"
            return None

        # Normalize difficulty to lowercase
        data["difficulty"] = data["difficulty"].strip().lower()

        # Strip whitespace from all text fields
        data["question"] = data["question"].strip()
        data["correct_answer"] = data["correct_answer"].strip()
        data["incorrect_answers"] = [a.strip() for a in data["incorrect_answers"]]
        data["category"] = data.get("category", "General Knowledge").strip()

        return data
    except asyncio.TimeoutError:
        logger.error("Ollama trivia generation timed out after %ss", _GENERATE_TIMEOUT)
        generate_trivia_json.last_error = "Generation timed out (took longer than 5 minutes)"
        return None
    except json.JSONDecodeError as exc:
        logger.warning("Ollama returned non-JSON trivia response: %s", exc)
        generate_trivia_json.last_error = "LLM returned non-JSON text — try again"
        return None
    except Exception:
        logger.exception("Ollama trivia generation failed")
        generate_trivia_json.last_error = "Unexpected error communicating with Ollama"
        return None


async def generate_text(
    prompt: str,
    host: str | None = None,
    model: str | None = None,
    temperature: float = 0.9,
) -> str | None:
    """Generate plain text via Ollama. Returns the text or None on failure."""
    client = AsyncClient(host=host or _DEFAULT_HOST)
    try:
        response = await asyncio.wait_for(
            client.chat(
                model=model or _DEFAULT_MODEL,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": temperature},
                keep_alive="30m",
            ),
            timeout=_GENERATE_TIMEOUT,
        )
        return response["message"]["content"].strip()
    except asyncio.TimeoutError:
        logger.error("Ollama text generation timed out after %ss", _GENERATE_TIMEOUT)
        return None
    except Exception:
        logger.exception("Ollama text generation failed")
        return None


_REASONING_TAG_RE = re.compile(
    r"<(?:reasoning|think)>.*?</(?:reasoning|think)>",
    re.DOTALL | re.IGNORECASE,
)

# Minimum character count for a non-degenerate chat reply.
_CHAT_MIN_CHARS = 15


def _strip_reasoning(text: str) -> str:
    """Remove <reasoning>…</reasoning> and <think>…</think> blocks from output."""
    return _REASONING_TAG_RE.sub("", text).strip()


def _is_degenerate(text: str, last_assistant_content: str | None) -> bool:
    """Return True if the reply is too short or a pure repeat of the last turn."""
    if len(text) < _CHAT_MIN_CHARS:
        return True
    if last_assistant_content and text == last_assistant_content:
        return True
    return False


async def generate_chat(
    messages: list[dict],
    host: str | None = None,
    model: str | None = None,
    temperature: float = 0.85,
    options: dict | None = None,
) -> str | None:
    """Send a multi-turn conversation to Ollama and return the reply text.

    *messages* is a list of ``{"role": ..., "content": ...}`` dicts.  Supports
    ``"system"`` role for a system prompt as the first entry.  Returns None on
    failure.

    *options* is merged over the defaults and passed to Ollama, allowing
    callers (e.g. a future voice path) to override num_ctx, num_predict,
    or temperature without touching this function.

    Reasoning tags (<reasoning>/<think>) are stripped before returning.
    On a degenerate first reply (empty, too short, pure repetition), one retry
    is attempted with temperature bumped by 0.1.
    """
    client = AsyncClient(host=host or _DEFAULT_HOST)
    base_opts: dict = {
        "temperature": temperature,
        "num_ctx": 8192,        # explicit window — don't rely on Ollama's default
        "num_predict": 800,     # raised from 500; enough for substantive answers
        "top_p": 0.92,
        "repeat_penalty": 1.05,
    }
    if options:
        base_opts.update(options)

    # Find the last assistant turn so we can detect pure-repetition degeneracy.
    last_assistant = next(
        (m["content"] for m in reversed(messages) if m.get("role") == "assistant"),
        None,
    )

    async def _call(opts: dict) -> str | None:
        try:
            response = await asyncio.wait_for(
                client.chat(
                    model=model or _DEFAULT_MODEL,
                    messages=messages,
                    options=opts,
                    keep_alive="30m",
                ),
                timeout=_GENERATE_TIMEOUT,
            )
            raw = response["message"]["content"].strip()
            return _strip_reasoning(raw)
        except asyncio.TimeoutError:
            logger.error("Ollama chat generation timed out after %ss", _GENERATE_TIMEOUT)
            return None
        except Exception:
            logger.exception("Ollama chat generation failed")
            return None

    result = await _call(base_opts)
    if result is not None and _is_degenerate(result, last_assistant):
        logger.warning("Degenerate chat reply detected (%d chars), retrying with higher temperature", len(result))
        retry_opts = {**base_opts, "temperature": min(base_opts["temperature"] + 0.1, 1.0)}
        result = await _call(retry_opts)

    return result
