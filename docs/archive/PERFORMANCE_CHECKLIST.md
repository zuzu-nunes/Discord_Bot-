# Performance Checklist

**Last updated:** 2026-03-28

## Data Access

- [x] **O(n) audit log scans** — `utils/GamblingAudit.py` `get_recent_transaction_count()` does a linear reverse scan of the full audit log for every gambling command. Consider maintaining per-user rolling window counters or an indexed structure.
- [x] **Full leaderboard rebuild on stats request** — `utils/ServerLeaderboard.py` `summarize_game_stats()` rebuilds the summary for all games every call. Cache the result with a short TTL or dirty flag.
- [ ] **Backfill on every new user** — `seed_transactions_from_game_stats()` runs an O(games) operation for every newly created user entry. Could batch or defer this.

## Music

- [ ] **yt-dlp extraction hangs** — `PLAYLIST_EXTRACT_TIMEOUT` is 180 seconds with no retry logic. Consider adding a retry with exponential backoff, or at least logging when the timeout fires.
- [ ] **No caching of extracted URLs** — Each play command re-extracts the stream URL even for recently played tracks. A short-lived cache (5-10 min TTL) would speed up replays.

## Embeds and UI

- [x] **Pagination without bounds checking** — Queue display and leaderboard pages don't validate page numbers before slicing lists. Could cause empty pages or index errors.
- [x] **Embed field limits** — Discord limits embeds to 25 fields and 6000 chars total. Large leaderboards or queues could hit these limits without truncation logic.

## JSON I/O

- [ ] **Audit log read/write scalability** — The audit log (`server_gambling_log.json`) grows unbounded (only purges entries >31 days). Every save rewrites the entire file. For a busy server this file can get massive. Investigate: (a) whether full-file rewrites on every transaction create latency, (b) whether an append-only format or chunked file strategy would be better, (c) whether the 31-day purge window is aggressive enough.
- [ ] **Full-file rewrite on every leaderboard change** — `ServerLeaderboard._save_data()` serializes the entire user database on every currency change. Profile whether this becomes a bottleneck as user count grows. Consider batched/debounced writes (e.g., dirty flag + periodic flush) if latency is measurable.
- [ ] **Startup data loading** — All JSON files are loaded synchronously at import time. For large data files, consider async loading in `cog_load()` hooks.

## General

- [ ] **No connection pooling for yt-dlp** — Each extraction spawns a new process. For high-traffic servers, a process pool could help.
