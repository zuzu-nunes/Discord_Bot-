"""Report manager — user-submitted bug/issue reports backed by JSON.

Manages a simple report log where users can flag transaction IDs
(gambling audit or bank audit) as potentially bugged, with a reason.
Reports are stored in ``data/reports.json``.
"""

import asyncio
import json
import logging
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

REPORTS_DATA_FILE = "data/reports.json"


def _atomic_write(file_path: str, data) -> None:
    """Atomic synchronous JSON write via temp-file-then-rename."""
    target_dir = os.path.dirname(os.path.abspath(file_path))
    os.makedirs(target_dir, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=target_dir, suffix=".tmp", delete=False, encoding="utf-8"
        ) as tmp:
            temp_path = tmp.name
            json.dump(data, tmp, indent=2, sort_keys=True)
        os.replace(temp_path, file_path)
    except Exception:
        logger.exception("Failed to write reports file %s", file_path)
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        raise


class ReportManager:
    """Manages user-submitted bug/issue reports."""

    def __init__(self, data_file: str = REPORTS_DATA_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._data = self._load_data()
        self._index: dict[str, dict] = {
            r["report_id"]: r for r in self._data.get("reports", [])
        }

    def _load_data(self) -> dict:
        if not os.path.exists(self.data_file):
            return {"reports": []}
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return {"reports": []}
            data.setdefault("reports", [])
            return data
        except (json.JSONDecodeError, OSError):
            logger.warning("Could not read reports file; starting fresh")
            return {"reports": []}

    async def _save(self) -> None:
        snapshot = {"reports": list(self._data["reports"])}
        await asyncio.to_thread(_atomic_write, self.data_file, snapshot)

    async def create_report(self, user_id: int, username: str,
                            transaction_id: str, reason: str) -> dict:
        """Create a new report. Returns the report dict."""
        async with self._lock:
            report_id = f"RPT-{uuid.uuid4().hex[:8].upper()}"
            now = time.time()
            report = {
                "report_id": report_id,
                "user_id": int(user_id),
                "username": username,
                "transaction_id": transaction_id.strip(),
                "reason": reason.strip(),
                "timestamp": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
                "timestamp_unix": now,
            }
            self._data["reports"].append(report)
            self._index[report_id] = report
            await self._save()
            return report

    def get_user_reports(self, user_id: int, limit: int = 10) -> list[dict]:
        """Return the most recent reports by a user, newest first."""
        uid = int(user_id)
        user_reports = [
            r for r in self._data["reports"] if r.get("user_id") == uid
        ]
        user_reports.sort(key=lambda r: r.get("timestamp_unix", 0), reverse=True)
        return user_reports[:limit]

    def get_all_reports(self, limit: int = 10) -> list[dict]:
        """Return the most recent reports across all users, newest first."""
        reports = list(self._data["reports"])
        reports.sort(key=lambda r: r.get("timestamp_unix", 0), reverse=True)
        return reports[:limit]

    def get_total_report_count(self) -> int:
        """Return total number of reports."""
        return len(self._data["reports"])

    def find_report(self, report_id: str) -> dict | None:
        """Look up a report by ID."""
        return self._index.get(report_id.strip().upper())
