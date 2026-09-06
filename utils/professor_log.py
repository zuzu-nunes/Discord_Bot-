"""Structured event log for VoiceProfessor sessions.

Appends JSON-lines to data/professor_events.jsonl during operation.
The `!professor review` command calls build_review() to produce a
timestamped JSON report at data/professor_review_<ts>.json.

Event types
-----------
session_start   channel, guild
session_end     channel, guild, duration_s
stt             user, text, word_count, nsp_min
stt_drop        user, items:[{text,reason}]
wake            user
triggered       user, text
resp            user, text, word_count, latency_s
resp_cancelled  user
llm_error       error
tts_error       sentence, error
"""

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

_LOG_PATH = Path(os.getenv("PROFESSOR_LOG_PATH", "data/professor_events.jsonl"))
_MAX_AGE_HOURS = 72       # prune entries older than this on session_start
_lock = Lock()


# ── Write ─────────────────────────────────────────────────────────────────────

def log_event(event: str, **kwargs) -> None:
    entry = {"ts": time.time(), "event": event, **kwargs}
    with _lock:
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def prune_old_events() -> None:
    """Drop entries older than _MAX_AGE_HOURS.  Call on session_start."""
    if not _LOG_PATH.exists():
        return
    cutoff = time.time() - _MAX_AGE_HOURS * 3600
    kept: list[str] = []
    with _LOG_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                if json.loads(line).get("ts", 0) >= cutoff:
                    kept.append(line)
            except json.JSONDecodeError:
                pass
    with _lock:
        _LOG_PATH.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")


# ── Read ──────────────────────────────────────────────────────────────────────

def read_events(max_age_hours: float = 24.0) -> list[dict]:
    cutoff = time.time() - max_age_hours * 3600
    if not _LOG_PATH.exists():
        return []
    events: list[dict] = []
    with _LOG_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
                if e.get("ts", 0) >= cutoff:
                    events.append(e)
            except json.JSONDecodeError:
                pass
    return events


# ── Analysis ──────────────────────────────────────────────────────────────────

def _ts_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%H:%M:%S")


def _repetition_score(text: str) -> float:
    """0–1: fraction of words that are exact duplicates of their predecessor."""
    words = text.lower().split()
    if len(words) < 3:
        return 0.0
    repeats = sum(1 for i in range(1, len(words)) if words[i] == words[i - 1])
    return repeats / (len(words) - 1)


def _split_into_sessions(events: list[dict]) -> list[list[dict]]:
    """Group events into sessions delimited by session_start."""
    sessions: list[list[dict]] = []
    current: list[dict] = []
    for e in events:
        if e["event"] == "session_start":
            if current:
                sessions.append(current)
            current = [e]
        else:
            current.append(e)
    if current:
        sessions.append(current)
    return sessions


def _analyze_session(evs: list[dict]) -> dict:
    start_e = evs[0] if evs[0]["event"] == "session_start" else None
    end_e   = next((e for e in evs if e["event"] == "session_end"), None)

    start_ts = evs[0]["ts"]
    end_ts   = end_e["ts"] if end_e else evs[-1]["ts"]
    duration_s = round(end_ts - start_ts)

    speakers:   dict[str, int] = {}
    issues:     list[dict]     = []
    convos:     list[dict]     = []

    stt_total    = 0
    stt_drop_total = 0
    triggered    = 0
    resp_ok      = 0
    resp_cancel  = 0
    llm_errors   = 0
    tts_errors   = 0

    # Track pending triggered events to pair with resp
    pending: dict[str, float] = {}   # user → ts of trigger

    for e in evs:
        ev = e["event"]
        ts = e["ts"]

        if ev == "stt":
            stt_total += 1
            user = e.get("user", "?")
            speakers[user] = speakers.get(user, 0) + 1
            text = e.get("text", "")
            # Flag Whisper hallucination patterns that slipped through the filter
            rep = _repetition_score(text)
            wc  = e.get("word_count", len(text.split()))
            if rep >= 0.4 and wc >= 6:
                issues.append({
                    "type":  "whisper_loop",
                    "ts":    _ts_iso(ts),
                    "user":  user,
                    "text":  text[:120],
                    "rep_score": round(rep, 2),
                })
            elif wc >= 60:
                issues.append({
                    "type": "very_long_stt",
                    "ts":   _ts_iso(ts),
                    "user": user,
                    "text": text[:120] + "…",
                    "word_count": wc,
                })

        elif ev == "stt_drop":
            stt_drop_total += len(e.get("items", []))

        elif ev == "triggered":
            triggered += 1
            pending[e.get("user", "?")] = ts

        elif ev == "resp":
            resp_ok += 1
            user    = e.get("user", "?")
            text    = e.get("text", "")
            latency = e.get("latency_s")
            wc      = e.get("word_count", len(text.split()))
            # Flag suspiciously short replies
            if wc <= 2:
                issues.append({
                    "type":    "very_short_resp",
                    "ts":      _ts_iso(ts),
                    "user":    user,
                    "resp":    text,
                    "words":   wc,
                })
            # Pair with trigger for conversation log
            trigger_ts = pending.pop(user, None)
            convos.append({
                "ts":         _ts_iso(ts),
                "user":       user,
                "latency_s":  latency,
                "resp_words": wc,
                "resp":       text[:200],
            })

        elif ev == "resp_cancelled":
            resp_cancel += 1

        elif ev == "llm_error":
            llm_errors += 1
            issues.append({
                "type":  "llm_error",
                "ts":    _ts_iso(ts),
                "error": e.get("error", "")[:120],
            })

        elif ev == "tts_error":
            tts_errors += 1

    orphaned = len(pending)   # triggered but no resp and no cancel recorded
    if orphaned:
        issues.append({
            "type": "orphaned_triggers",
            "count": orphaned,
            "users": list(pending.keys()),
        })

    return {
        "start":           _ts_iso(start_ts),
        "end":             _ts_iso(end_ts),
        "duration_min":    round(duration_s / 60, 1),
        "channel":         start_e.get("channel", "?") if start_e else "?",
        "guild":           start_e.get("guild", "?") if start_e else "?",
        "speakers":        dict(sorted(speakers.items(), key=lambda x: -x[1])),
        "counts": {
            "utterances_heard":    stt_total,
            "utterances_dropped":  stt_drop_total,
            "triggered_llm":       triggered,
            "responses_ok":        resp_ok,
            "responses_cancelled": resp_cancel,
            "llm_errors":          llm_errors,
            "tts_errors":          tts_errors,
        },
        "issues":          issues,
        "conversations":   convos,
    }


def build_review(events: list[dict], hours: float) -> dict:
    sessions      = _split_into_sessions(events)
    session_data  = [_analyze_session(s) for s in sessions]

    total_utt     = sum(s["counts"]["utterances_heard"]   for s in session_data)
    total_drop    = sum(s["counts"]["utterances_dropped"] for s in session_data)
    total_trig    = sum(s["counts"]["triggered_llm"]      for s in session_data)
    total_resp    = sum(s["counts"]["responses_ok"]       for s in session_data)
    total_cancel  = sum(s["counts"]["responses_cancelled"] for s in session_data)
    total_issues  = sum(len(s["issues"]) for s in session_data)

    return {
        "generated_at":    datetime.now(timezone.utc).isoformat(),
        "window_hours":    hours,
        "event_count":     len(events),
        "session_count":   len(session_data),
        "totals": {
            "utterances_heard":    total_utt,
            "utterances_dropped":  total_drop,
            "triggered_llm":       total_trig,
            "responses_ok":        total_resp,
            "responses_cancelled": total_cancel,
            "issue_count":         total_issues,
        },
        "sessions": session_data,
    }


# ── Embed helper (returns field dicts, not a discord.Embed — no discord dep) ──

def format_review_fields(review: dict, json_path: str) -> list[dict]:
    """Return a list of {name, value, inline} dicts for a Discord embed."""
    t = review["totals"]
    s = review["session_count"]

    resp_rate = (
        f"{t['responses_ok']}/{t['triggered_llm']} "
        f"({100*t['responses_ok']//max(t['triggered_llm'],1)}%)"
        if t["triggered_llm"] else "—"
    )

    fields = [
        {"name": "Sessions",  "value": str(s), "inline": True},
        {"name": "Utterances heard",   "value": str(t["utterances_heard"]),   "inline": True},
        {"name": "Dropped (noise/nsp)", "value": str(t["utterances_dropped"]), "inline": True},
        {"name": "Triggered LLM",      "value": str(t["triggered_llm"]),      "inline": True},
        {"name": "Responses",          "value": resp_rate,                     "inline": True},
        {"name": "Cancelled (barge)",  "value": str(t["responses_cancelled"]), "inline": True},
    ]

    # Summarise issues across all sessions
    all_issues: list[dict] = []
    for sess in review["sessions"]:
        all_issues.extend(sess["issues"])

    if all_issues:
        lines = []
        for iss in all_issues[:8]:
            ty = iss["type"]
            ts = iss.get("ts", "")
            if ty == "whisper_loop":
                lines.append(f"⚠ `{ts}` Whisper loop [{iss['user']}]: \"{iss['text'][:50]}…\"")
            elif ty == "very_long_stt":
                lines.append(f"⚠ `{ts}` Long STT [{iss['user']}] {iss['word_count']}w")
            elif ty == "very_short_resp":
                lines.append(f"⚠ `{ts}` Short resp [{iss['user']}]: \"{iss['resp']}\"")
            elif ty == "llm_error":
                lines.append(f"🔴 `{ts}` LLM error: {iss['error'][:60]}")
            elif ty == "orphaned_triggers":
                lines.append(f"⚠ {iss['count']} orphaned trigger(s): {iss['users']}")
        if len(all_issues) > 8:
            lines.append(f"…and {len(all_issues)-8} more")
        fields.append({"name": f"Issues ({len(all_issues)})", "value": "\n".join(lines), "inline": False})
    else:
        fields.append({"name": "Issues", "value": "✅ None", "inline": False})

    fields.append({"name": "JSON report", "value": f"`{json_path}`", "inline": False})
    return fields
