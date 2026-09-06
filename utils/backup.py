"""Startup data-file backup utility.

Copies critical JSON data files into ``data/backups/`` with a timestamped
suffix so the bot always has recent restore points.  Only the five most
recent backups per file are kept.
"""

import logging
import shutil
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# Project root is one level up from this file's directory (utils/).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

_BACKUP_DIR = _PROJECT_ROOT / "data" / "backups"

# Files to back up (paths relative to the project root).
_DATA_FILES: list[Path] = [
    _PROJECT_ROOT / "data" / "server_leaderboard_data.json",
    _PROJECT_ROOT / "data" / "server_gambling_log.json",
    _PROJECT_ROOT / "data" / "game_states.json",
    _PROJECT_ROOT / "data" / "radio_stations.json",
]

_MAX_BACKUPS_PER_FILE = 5


def backup_data_files() -> None:
    """Back up each data file that exists on disk.

    Safe to call at any point during startup — failures are logged as
    warnings and never propagate.
    """
    try:
        _BACKUP_DIR.mkdir(parents=True, exist_ok=True)

        for src in _DATA_FILES:
            if not src.exists():
                logger.info("Backup skipped (file not found): %s", src.name)
                continue

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = _BACKUP_DIR / f"{src.stem}.{timestamp}.json"

            try:
                shutil.copy2(src, dest)
                logger.info("Backed up %s -> %s", src.name, dest.name)
            except Exception:
                logger.warning("Failed to back up %s", src.name, exc_info=True)
                continue

            # Cleanup: keep only the N most recent backups for this file.
            _prune_old_backups(src.stem)

    except Exception:
        logger.warning("Backup routine failed — continuing startup", exc_info=True)


def _prune_old_backups(stem: str) -> None:
    """Keep only the *_MAX_BACKUPS_PER_FILE* newest backups whose name
    starts with *stem*."""
    backups = sorted(
        _BACKUP_DIR.glob(f"{stem}.*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in backups[_MAX_BACKUPS_PER_FILE:]:
        try:
            old.unlink()
            logger.info("Removed old backup: %s", old.name)
        except Exception:
            logger.warning("Could not remove old backup %s", old.name, exc_info=True)
