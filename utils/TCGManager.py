"""
utils/TCGManager.py — Trading card game pack opening and collection manager.

Card structure (data/cards.json):
  id           int     1–151, unique card identifier
  name         str     Display name (placeholder until Gemini art is provided)
  category     str     "member" | "pop_culture" | "video_game"
  base_rarity  str     "common" | "uncommon" | "rare"
  holo_variant str     "none"  – no special variant
                       "holo"  – holo version exists (same art, foil treatment)
                       "ultra" – ultra-holo version exists (unique art, rarest tier)
  image_normal str     URL for base art (empty until Gemini art is provided)
  image_holo   str     URL for holo/ultra art (empty until provided)
  description  str     Lore text
  flavor_text  str     Short italic flavour quote

Collection storage (data/tcg_collections.json):
  { "user_id": { "1_normal": 2, "127_holo": 1, "142_ultra": 1 } }

Pack of 7 slots:
  Slots 1–4   Common slot   → picks from common card pool (normal variant)
  Slots 5–6   Uncommon slot → picks from uncommon card pool (normal variant)
  Slot 7      Rare slot:
                 8%  → ultra rare  (holo_variant == "ultra", always ultra variant)
                25%  → holo rare   (holo_variant == "holo", holo variant)
                67%  → rare        (any rare card, normal variant)
"""

import asyncio
import json
import logging
import os
import tempfile

from utils.rng import create_rng

logger = logging.getLogger(__name__)

CARDS_FILE = "data/cards.json"
COLLECTIONS_FILE = "data/tcg_collections.json"

PACK_COST = 500
CARDS_PER_PACK = 7

# Probability thresholds for the rare slot (evaluated against random float 0.0–1.0)
_ULTRA_THRESHOLD = 0.08   # 0.00–0.08 → ultra rare  ( 8% of packs)
_HOLO_THRESHOLD  = 0.33   # 0.08–0.33 → holo rare   (25% of packs)
#                  > 0.33 → normal rare               (67% of packs)

RARITY_COLORS: dict[str, int] = {
    "common":   0x95A5A6,   # gray
    "uncommon": 0x2ECC71,   # green
    "rare":     0x3498DB,   # blue
    "holo":     0x9B59B6,   # purple
    "ultra":    0xFFD700,   # gold
}

RARITY_LABELS: dict[str, str] = {
    "common":   "Common",
    "uncommon": "Uncommon",
    "rare":     "Rare",
    "holo":     "✨ Holo Rare",
    "ultra":    "💎 Ultra Rare",
}

RARITY_BADGES: dict[str, str] = {
    "common":   "⬜",
    "uncommon": "🟩",
    "rare":     "🟦",
    "holo":     "✨",
    "ultra":    "💎",
}


def _card_key(card_id: int, variant: str) -> str:
    """Build the collection dict key for a (card_id, variant) pair.

    Example: _card_key(42, "holo") → "42_holo"
    """
    return f"{card_id}_{variant}"


class TCGManager:
    """Manages TCG card data and user collections."""

    def __init__(
        self,
        cards_file: str = CARDS_FILE,
        collections_file: str = COLLECTIONS_FILE,
    ):
        self._lock = asyncio.Lock()
        self.cards_file = cards_file
        self.collections_file = collections_file
        self._cards: list[dict] = []
        self._cards_by_id: dict[int, dict] = {}
        self._collections: dict[str, dict[str, int]] = {}
        self._rng = create_rng()
        self._load_cards()
        self._load_collections()

    # ── Card data loading ─────────────────────────────────────────────────

    def _load_cards(self) -> None:
        if not os.path.exists(self.cards_file):
            logger.warning("TCG cards file not found: %s", self.cards_file)
            return
        try:
            with open(self.cards_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self._cards = data.get("cards", [])
            self._cards_by_id = {c["id"]: c for c in self._cards}
            logger.info("Loaded %d TCG cards", len(self._cards))
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to load TCG cards: %s", exc)

    # ── Collection persistence ────────────────────────────────────────────

    def _load_collections(self) -> None:
        if not os.path.exists(self.collections_file):
            return
        try:
            with open(self.collections_file, "r", encoding="utf-8") as fh:
                self._collections = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to load TCG collections: %s", exc)

    async def _save_collections(self) -> None:
        """Atomic write of collections to disk. Must be called inside self._lock."""
        target_dir = os.path.dirname(self.collections_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=target_dir, suffix=".tmp",
                delete=False, encoding="utf-8",
            ) as tmp:
                temp_path = tmp.name
                json.dump(self._collections, tmp, indent=2)
            os.replace(temp_path, self.collections_file)
        except Exception:
            logger.exception("Failed to save TCG collections")
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    # ── Pack opening ──────────────────────────────────────────────────────

    def open_pack(self) -> list[dict]:
        """Roll a pack of CARDS_PER_PACK cards.

        Returns a list of dicts:
            {"card": <card dict from cards.json>, "variant": "normal"|"holo"|"ultra"}
        """
        rng = self._rng
        commons        = [c for c in self._cards if c["base_rarity"] == "common"]
        uncommons      = [c for c in self._cards if c["base_rarity"] == "uncommon"]
        rares_plain    = [c for c in self._cards if c["base_rarity"] == "rare" and c["holo_variant"] == "none"]
        rares_holo     = [c for c in self._cards if c["base_rarity"] == "rare" and c["holo_variant"] == "holo"]
        ultras         = [c for c in self._cards if c["holo_variant"] == "ultra"]

        # Graceful fallbacks if the card file is incomplete
        if not commons:
            commons = self._cards or [{"id": 0, "name": "Unknown", "base_rarity": "common", "holo_variant": "none",
                                        "category": "member", "image_normal": "", "image_holo": "",
                                        "description": "", "flavor_text": ""}]
        if not uncommons:
            uncommons = commons
        all_rares = rares_plain + rares_holo
        if not all_rares:
            all_rares = uncommons

        result: list[dict] = []

        # Slots 1–4: common
        for _ in range(4):
            result.append({"card": rng.choice(commons), "variant": "normal"})

        # Slots 5–6: uncommon
        for _ in range(2):
            result.append({"card": rng.choice(uncommons), "variant": "normal"})

        # Slot 7: rare slot
        roll = rng.random()
        if roll < _ULTRA_THRESHOLD and ultras:
            result.append({"card": rng.choice(ultras), "variant": "ultra"})
        elif roll < _HOLO_THRESHOLD and rares_holo:
            result.append({"card": rng.choice(rares_holo), "variant": "holo"})
        else:
            result.append({"card": rng.choice(all_rares), "variant": "normal"})

        return result

    # ── Collection management ─────────────────────────────────────────────

    async def add_to_collection(self, user_id: int, pulls: list[dict]) -> None:
        """Persist a list of pulled cards into the user's collection."""
        uid = str(user_id)
        async with self._lock:
            if uid not in self._collections:
                self._collections[uid] = {}
            for pull in pulls:
                key = _card_key(pull["card"]["id"], pull["variant"])
                self._collections[uid][key] = self._collections[uid].get(key, 0) + 1
            await self._save_collections()

    def get_collection(self, user_id: int) -> dict[str, int]:
        """Return {card_key: count} for the user (copy)."""
        return dict(self._collections.get(str(user_id), {}))

    def get_unique_count(self, user_id: int) -> int:
        """Number of distinct card variants the user owns."""
        return len(self._collections.get(str(user_id), {}))

    def get_total_count(self, user_id: int) -> int:
        """Total cards owned including duplicates."""
        return sum(self._collections.get(str(user_id), {}).values())

    # ── Card lookup ───────────────────────────────────────────────────────

    def get_card_by_id(self, card_id: int) -> dict | None:
        return self._cards_by_id.get(card_id)

    def search_cards(self, query: str) -> list[dict]:
        """Case-insensitive substring search by card name."""
        q = query.lower()
        return [c for c in self._cards if q in c["name"].lower()]

    def total_cards(self) -> int:
        return len(self._cards)

    def all_cards(self) -> list[dict]:
        return list(self._cards)

    # ── Display helpers ───────────────────────────────────────────────────

    @staticmethod
    def effective_rarity(card: dict, variant: str) -> str:
        """Map a (card, variant) pull to its display rarity key."""
        if variant == "ultra":
            return "ultra"
        if variant == "holo":
            return "holo"
        return card.get("base_rarity", "common")
