"""Single source of truth for the bot's version and lines-of-code stats.

The live bot runs as a container that is built from a fresh checkout and then
**stripped of git** (only the necessary files are copied in), so ``git`` is not
available at runtime. To keep a meaningful version number we *stamp* the build:
``utils.build_meta`` is invoked once during the image build (see ``Containerfile``)
to write ``build_info.json`` — capturing the git commit, branch, UTC build time,
and a one-time lines-of-code count. At runtime everything (the ``!loc`` / ``!host``
commands and the Activity "About the Bot" page) reads that stamped file, so the
command side and the web UI always report identical numbers without ever walking
the filesystem or shelling out to git.

Resolution order for version info:
  1. ``build_info.json`` (written at image-build time) — the container path.
  2. Environment variables ``BOT_GIT_COMMIT`` / ``BOT_BUILD_TIME`` — escape hatch
     for automated builds that prefer env injection over the stamp step.
  3. Live ``git`` — local development, where the repo is intact.
  4. ``"unknown"`` — never raise; a missing version must not crash the bot.

LOC is read from the stamp first, then computed live (and cached) as a dev
fallback. Computing it live walks the tree, so the build-time stamp keeps the
command/UI instant in production.
"""

from __future__ import annotations

import datetime
import json
import os
import subprocess
from typing import Optional

# Repo root = parent of this file's directory (utils/ lives at the repo root).
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_INFO_PATH = os.path.join(REPO_ROOT, "build_info.json")

# Lines-of-code counting -------------------------------------------------------
# Scope: *everything* including vendored code (rvc/, tts_module/). We still skip
# directories that hold dependencies, build artifacts, binaries, or live data —
# none of which are "lines of code we wrote/ship as source".
_EXCLUDE_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".idea", ".claude", "dist", ".turbo", "data", "models", "assets",
    ".github",  # workflow YAML only; keep the count to actual program source
})
# Extensions counted as source code.
_CODE_EXTENSIONS = frozenset({
    ".py", ".pyi",
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".css", ".scss", ".html",
    ".sh", ".bash",
})

# Module-level caches so repeated calls are free.
_stamp_cache: Optional[dict] = None
_stamp_loaded = False
_loc_cache: Optional[dict] = None


def count_lines_of_code(root: str = REPO_ROOT) -> dict:
    """Walk ``root`` and tally lines across all source files.

    Returns ``{"total": int, "files": int, "by_language": {ext: lines}}``.
    Pure/​synchronous — intended for the build step or a dev-mode fallback, not
    the hot path. Unreadable files are skipped silently.
    """
    total = 0
    files = 0
    by_language: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        # Prune excluded directories in-place so os.walk never descends them.
        dirnames[:] = [d for d in dirnames if d not in _EXCLUDE_DIRS]
        for name in filenames:
            ext = os.path.splitext(name)[1].lower()
            if ext not in _CODE_EXTENSIONS:
                continue
            path = os.path.join(dirpath, name)
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                    n = sum(1 for _ in fh)
            except OSError:
                continue
            total += n
            files += 1
            by_language[ext] = by_language.get(ext, 0) + n
    return {"total": total, "files": files, "by_language": by_language}


def _git(*args: str) -> Optional[str]:
    """Run a git command from the repo root; return stripped stdout or None."""
    try:
        result = subprocess.run(
            ["git", *args], cwd=REPO_ROOT,
            capture_output=True, text=True, timeout=5,
        )
    except Exception:
        return None
    if result.returncode != 0:
        return None
    out = result.stdout.strip()
    return out or None


def _load_stamp() -> Optional[dict]:
    """Read build_info.json once (cached). Returns None if absent/unreadable."""
    global _stamp_cache, _stamp_loaded
    if _stamp_loaded:
        return _stamp_cache
    _stamp_loaded = True
    try:
        with open(BUILD_INFO_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        _stamp_cache = data if isinstance(data, dict) else None
    except (OSError, ValueError):
        _stamp_cache = None
    return _stamp_cache


def get_version_info() -> dict:
    """Resolve the bot's version, never raising.

    Returns ``{"commit", "branch", "built_at", "source"}`` where ``commit`` is a
    short hash (or ``None``), ``built_at`` is an ISO-8601 UTC string (or ``None``),
    and ``source`` is one of ``"stamp" | "env" | "git" | "unknown"``.
    """
    stamp = _load_stamp()
    if stamp:
        commit = stamp.get("commit") or None
        if commit == "unknown":
            commit = None
        return {
            "commit": commit,
            "branch": stamp.get("branch") or None,
            "built_at": stamp.get("built_at") or None,
            "source": "stamp",
        }

    env_commit = os.environ.get("BOT_GIT_COMMIT")
    env_built = os.environ.get("BOT_BUILD_TIME")
    if env_commit or env_built:
        return {
            "commit": (env_commit or None),
            "branch": os.environ.get("BOT_GIT_BRANCH") or None,
            "built_at": (env_built or None),
            "source": "env",
        }

    commit = _git("rev-parse", "--short", "HEAD")
    if commit:
        return {
            "commit": commit,
            "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "built_at": _git("log", "-1", "--format=%cI"),
            "source": "git",
        }

    return {"commit": None, "branch": None, "built_at": None, "source": "unknown"}


def _format_built_at(built_at: Optional[str]) -> Optional[str]:
    """Render an ISO timestamp as ``YYYY-MM-DD HH:MM UTC``; pass through on error."""
    if not built_at:
        return None
    try:
        dt = datetime.datetime.fromisoformat(built_at.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(datetime.timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return built_at


def format_version() -> str:
    """Human-readable version string shared by the command and the Activity UI.

    Examples: ``"4200db1 · built 2026-06-21 18:30 UTC"``,
    ``"built 2026-06-21 18:30 UTC"`` (no commit), or ``"unknown"``.
    """
    info = get_version_info()
    commit = info.get("commit")
    built = _format_built_at(info.get("built_at"))
    if commit and built:
        return f"{commit} · built {built}"
    if commit:
        return commit
    if built:
        return f"built {built}"
    return "unknown"


def get_loc() -> dict:
    """Lines-of-code stats: the stamped value if present, else a cached live walk."""
    global _loc_cache
    stamp = _load_stamp()
    if stamp and isinstance(stamp.get("loc"), dict):
        return stamp["loc"]
    if _loc_cache is None:
        _loc_cache = count_lines_of_code()
    return _loc_cache


def build_stamp(commit: str = "unknown", branch: str = "unknown",
                now: Optional[str] = None) -> dict:
    """Assemble the full build-info payload written at image-build time."""
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    return {
        "commit": commit or "unknown",
        "branch": branch or "unknown",
        "built_at": now,
        "loc": count_lines_of_code(),
    }


def _main() -> None:
    """CLI entry point used by the container build to stamp ``build_info.json``.

    Usage: ``python -m utils.build_meta --commit <hash> --branch <name>
    [--out build_info.json]``. Both git fields default to ``"unknown"`` so an
    automated build that doesn't pass them still records a real build time + LOC.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Stamp build_info.json")
    parser.add_argument("--commit", default="unknown")
    parser.add_argument("--branch", default="unknown")
    parser.add_argument("--out", default=BUILD_INFO_PATH)
    args = parser.parse_args()

    payload = build_stamp(commit=args.commit, branch=args.branch)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    loc = payload["loc"]
    print(
        f"Stamped {args.out}: commit={payload['commit']} "
        f"built_at={payload['built_at']} "
        f"loc={loc['total']} lines across {loc['files']} files"
    )


if __name__ == "__main__":
    _main()
