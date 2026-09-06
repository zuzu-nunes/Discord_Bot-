import { useEffect, useRef, useState } from "react";
import type { Session } from "../discord";
import {
  searchMusic,
  musicQueue,
  getMusicState,
  proxyImg,
  type MusicSearchResult,
  type MusicSource,
  type MusicState,
} from "../api";
import "./musicsearch.css";

type Filter = "both" | MusicSource;

const FILTERS: { id: Filter; label: string }[] = [
  { id: "both", label: "All" },
  { id: "youtube", label: "▶ YouTube" },
  { id: "soundcloud", label: "☁ SoundCloud" },
];

const SOURCE_BADGE: Record<MusicSource, { label: string; cls: string }> = {
  youtube: { label: "YouTube", cls: "yt" },
  soundcloud: { label: "SoundCloud", cls: "sc" },
};

function fmtDur(secs: number | null): string {
  if (!secs || secs <= 0) return "";
  const s = Math.floor(secs);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

// ── Equalizer bars (now-playing indicator in DJ Booth header) ─────────────────

function Equalizer({ active }: { active: boolean }) {
  return (
    <span className={`ms-eq${active ? " ms-eq-active" : ""}`} aria-hidden="true">
      <span className="ms-eq-bar" />
      <span className="ms-eq-bar" />
      <span className="ms-eq-bar" />
      <span className="ms-eq-bar" />
    </span>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export function MusicSearch({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("both");
  const [results, setResults] = useState<MusicSearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [msg, setMsg] = useState("");
  const [queuing, setQueuing] = useState<string | null>(null);
  // URL that just finished queuing — drives the fly+slide animation on its row.
  const [justQueued, setJustQueued] = useState<string | null>(null);
  const [st, setSt] = useState<MusicState | null>(null);
  const reqId = useRef(0);
  const justQueuedTimer = useRef<number | null>(null);

  function refreshState() {
    getMusicState().then(setSt).catch(() => {});
  }
  useEffect(() => { refreshState(); }, []);

  async function doSearch() {
    const q = query.trim();
    if (!q || loading) return;
    setLoading(true);
    setMsg("");
    const id = ++reqId.current;
    try {
      const res = await searchMusic(q, filter, 10);
      if (id !== reqId.current) return;
      if (res.results) {
        setResults(res.results);
        setSearched(true);
        if (res.results.length === 0) setMsg("No results — try different words or another source.");
      } else {
        setMsg(res.reason ?? "Search failed. Try again.");
      }
    } catch (e) {
      if (id === reqId.current) setMsg(String(e));
    } finally {
      if (id === reqId.current) setLoading(false);
    }
  }

  async function queue(r: MusicSearchResult, position: "next" | "end") {
    if (queuing) return;
    setQueuing(r.url);
    setMsg("");
    try {
      const res = await musicQueue(r.url, position);
      if (!res.success) {
        setMsg(res.reason ?? "Couldn't queue that track.");
      } else {
        setMsg(`Added "${res.queued ?? r.title}" ${position === "next" ? "to play next" : "to queue"}.`);
        // Trigger the add-animation on this row.
        setJustQueued(r.url);
        if (justQueuedTimer.current) clearTimeout(justQueuedTimer.current);
        justQueuedTimer.current = window.setTimeout(() => setJustQueued(null), 900);
        refreshState();
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setQueuing(null);
    }
  }

  const cur = st?.current ?? null;

  return (
    <div className="ms">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎧 DJ Booth <span className="ms-beta">BETA</span></h1>
        <button onClick={refreshState} title="Refresh player">↻</button>
      </header>

      {/* Now-playing glass strip */}
      <section className="ms-now-glass">
        {cur ? (
          <>
            {cur.thumbnail && (
              <img className="ms-now-thumb" src={proxyImg(cur.thumbnail)} alt="" />
            )}
            <div className="ms-now-meta">
              <div className="ms-now-title">
                <Equalizer active={!!(st?.playing && !st?.paused)} />
                {cur.title}
              </div>
              <div className="muted">
                {st?.paused ? "Paused" : st?.playing ? "Playing" : "Stopped"}
                {" · "}
                {st?.queue_len ?? 0} track{(st?.queue_len ?? 0) === 1 ? "" : "s"} in queue
              </div>
            </div>
          </>
        ) : (
          <p className="muted ms-now-empty">
            {st?.connected
              ? "Nothing playing — queue something below."
              : "Queue a track and the bot joins your voice channel."}
          </p>
        )}
      </section>

      {/* Search bar */}
      <div className="ms-searchbar">
        <input
          className="ms-input"
          placeholder="🔎 Search songs, artists, links…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void doSearch(); }}
          autoFocus
        />
        <button className="ms-go" disabled={!query.trim() || loading} onClick={() => void doSearch()}>
          {loading ? "…" : "Search"}
        </button>
      </div>
      <div className="ms-filters" role="group" aria-label="Source">
        {FILTERS.map((f) => (
          <button
            key={f.id}
            className={`ms-chip ${filter === f.id ? "active" : ""}`}
            onClick={() => setFilter(f.id)}
          >
            {f.label}
          </button>
        ))}
      </div>

      {msg && <p className="ms-msg">{msg}</p>}

      {loading && results.length === 0 ? (
        <div className="ms-loading">
          <div className="spinner" aria-hidden />
          <p className="muted">Searching…</p>
        </div>
      ) : (
        <ul className="ms-results">
          {results.map((r, i) => {
            const badge = SOURCE_BADGE[r.source];
            const isBusy = queuing === r.url;
            const wasJustQueued = justQueued === r.url;
            return (
              <li
                key={`${r.url}-${i}`}
                className={`ms-row${wasJustQueued ? " ms-row-queued" : ""}`}
              >
                <div className="ms-thumb-wrap">
                  {r.thumbnail
                    ? <img className="ms-thumb" src={proxyImg(r.thumbnail)} alt="" loading="lazy" />
                    : <div className="ms-thumb ms-thumb-empty">🎵</div>}
                  {r.duration ? <span className="ms-dur">{fmtDur(r.duration)}</span> : null}
                </div>
                <div className="ms-info">
                  <div className="ms-title">{r.title}</div>
                  <div className="ms-sub">
                    <span className={`ms-badge ${badge.cls}`}>{badge.label}</span>
                    {r.uploader && <span className="ms-uploader">{r.uploader}</span>}
                  </div>
                </div>
                <div className="ms-actions">
                  <button
                    disabled={isBusy}
                    onClick={() => void queue(r, "next")}
                    title="Play next"
                    aria-label={`Play next: ${r.title}`}
                  >⏭</button>
                  <button
                    className="ms-queue"
                    disabled={isBusy}
                    onClick={() => void queue(r, "end")}
                    aria-label={`Add to queue: ${r.title}`}
                  >
                    {isBusy ? "…" : "Queue"}
                  </button>
                </div>

                {/* Glass shimmer overlay — plays on wasJustQueued */}
                <span className="ms-row-shimmer" aria-hidden="true" />
              </li>
            );
          })}
        </ul>
      )}

      {!loading && searched && results.length === 0 && !msg && (
        <p className="muted ms-empty">No results.</p>
      )}
      {!searched && !loading && (
        <p className="muted ms-hint">
          Search YouTube &amp; SoundCloud, then queue straight into the voice channel. Audio only.
        </p>
      )}
    </div>
  );
}
