import { useCallback, useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import type { TheaterState, TheaterCosmetics, PlaybackState } from "./types";
import { SEAT_COLORS, HAT_OPTIONS, EMOTE_OPTIONS } from "./types";
import { buildCinema, type CinemaHandle } from "./cinemaScene";
import "./theater.css";

// ── Minimal YT player interface (enough for our needs) ────────────────────
interface YTPlayerInstance {
  playVideo(): void;
  pauseVideo(): void;
  seekTo(seconds: number, allowSeekAhead?: boolean): void;
  getCurrentTime(): number;
  getPlayerState(): number;
  loadVideoById(videoId: string, startSeconds?: number): void;
  destroy(): void;
}

// ── YouTube IFrame API — module-level singleton so script loads once ───────
let _ytState: "idle" | "loading" | "ready" | "error" = "idle";
const _ytWaiters: Array<() => void> = [];

function loadYouTubeAPI(): Promise<void> {
  if (_ytState === "ready") return Promise.resolve();
  return new Promise<void>((resolve) => {
    _ytWaiters.push(resolve);
    if (_ytState !== "idle") return;
    _ytState = "loading";
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (window as any).onYouTubeIframeAPIReady = () => {
      _ytState = "ready";
      _ytWaiters.splice(0).forEach((w) => w());
    };
    const s = document.createElement("script");
    s.src = "https://www.youtube.com/iframe_api";
    s.onerror = () => {
      _ytState = "error";
      _ytWaiters.splice(0).forEach((w) => w());
    };
    document.head.appendChild(s);
    // Fallback: resolve (in error state) after 8 s
    setTimeout(() => {
      if (_ytState === "loading") {
        _ytState = "error";
        _ytWaiters.splice(0).forEach((w) => w());
      }
    }, 8000);
  });
}

// ── Helpers ───────────────────────────────────────────────────────────────
function parseYouTubeId(input: string): string | null {
  const s = input.trim();
  if (/^[A-Za-z0-9_-]{11}$/.test(s)) return s;
  try {
    const url = new URL(s);
    if (url.hostname.includes("youtube.com")) return url.searchParams.get("v");
    if (url.hostname === "youtu.be") return url.pathname.slice(1).split("?")[0];
  } catch { /* not a URL */ }
  return null;
}

function computeExpectedPosition(pb: PlaybackState, skew = 0): number {
  if (!pb.is_playing) return pb.position_seconds;
  const elapsed = Math.max(0, Date.now() / 1000 + skew - pb.last_updated_server_ts);
  return pb.position_seconds + elapsed * pb.playback_rate;
}

function formatTime(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const m = Math.floor(s / 60);
  return `${m}:${(s % 60).toString().padStart(2, "0")}`;
}

// ── Cosmetics persistence ─────────────────────────────────────────────────
const COSMETICS_KEY = "th_cosmetics";
function loadCosmetics(): TheaterCosmetics {
  try {
    const s = localStorage.getItem(COSMETICS_KEY);
    if (s) return JSON.parse(s) as TheaterCosmetics;
  } catch { /* ignore */ }
  return { bodyColor: SEAT_COLORS[0].value, hat: null };
}
function saveCosmetics(c: TheaterCosmetics) {
  try { localStorage.setItem(COSMETICS_KEY, JSON.stringify(c)); } catch { /* ignore */ }
}

// ── Silhouette SVG (back-of-head + optional hat) ──────────────────────────
function SilhouetteSVG({
  color,
  hat,
  width,
}: {
  color: string;
  hat: string | null;
  width: number;
}) {
  const h = Math.round((width * 70) / 54);
  return (
    <svg
      viewBox="0 0 54 70"
      width={width}
      height={h}
      overflow="visible"
      className="th-silhouette-svg"
      aria-hidden
    >
      {hat === "cowboy" && (
        <>
          <ellipse cx="27" cy="6" rx="22" ry="5" fill={color} />
          <path d="M 14 5 L 14 -4 Q 14 -16 27 -17 Q 40 -16 40 -4 L 40 5 Z" fill={color} />
        </>
      )}
      {hat === "party" && (
        <polygon points="27,-15 15,4 39,4" fill={color} />
      )}
      {hat === "cat" && (
        <>
          <polygon points="13,3 7,-13 21,-3" fill={color} />
          <polygon points="41,3 47,-13 33,-3" fill={color} />
        </>
      )}
      {hat === "tophat" && (
        <>
          <rect x="17" y="-13" width="20" height="17" rx="2" fill={color} />
          <rect x="12" y="2" width="30" height="4" rx="1" fill={color} />
        </>
      )}
      {hat === "crown" && (
        <path d="M 12 4 L 12 -8 L 19 -2 L 27 -13 L 35 -2 L 42 -8 L 42 4 Z" fill={color} />
      )}
      {/* Shoulders */}
      <path
        d="M 0 70 L 0 52 C 5 46 13 42 22 40 L 32 40 C 41 42 49 46 54 52 L 54 70 Z"
        fill={color}
      />
      {/* Neck */}
      <rect x="20" y="37" width="14" height="8" rx="3" fill={color} />
      {/* Head */}
      <ellipse cx="27" cy="22" rx="16" ry="20" fill={color} />
    </svg>
  );
}

// ── Gate overlay (satisfies autoplay-with-sound requirement) ─────────────
function TheaterGate({ onEnter }: { onEnter: () => void }) {
  return (
    <div className="th-gate">
      <div className="th-gate__icon">🎬</div>
      <div className="th-gate__title">Watch Party</div>
      <div className="th-gate__sub">
        Click to enter the theater and tune in to the show.
      </div>
      <button className="th-gate__btn" onClick={onEnter}>
        🍿 Enter the Theater
      </button>
    </div>
  );
}

// ── Host controls ─────────────────────────────────────────────────────────
function HostControls({
  playback,
  ytPlayerRef,
  skew,
  onSetSource,
  onPlay,
  onPause,
  onSeek,
}: {
  playback: PlaybackState;
  ytPlayerRef: React.RefObject<YTPlayerInstance | null>;
  skew: number;
  onSetSource: (type: "youtube" | "direct", id: string) => void;
  onPlay: (pos: number) => void;
  onPause: (pos: number) => void;
  onSeek: (pos: number) => void;
}) {
  const [urlInput, setUrlInput] = useState("");
  const [seekInput, setSeekInput] = useState("");
  const [showSeek, setShowSeek] = useState(false);

  const getPos = (): number => {
    try { return ytPlayerRef.current?.getCurrentTime() ?? computeExpectedPosition(playback, skew); }
    catch { return computeExpectedPosition(playback, skew); }
  };

  const handleLoad = () => {
    const v = urlInput.trim();
    if (!v) return;
    const ytId = parseYouTubeId(v);
    if (ytId) { onSetSource("youtube", ytId); setUrlInput(""); return; }
    if (v.startsWith("http")) { onSetSource("direct", v); setUrlInput(""); }
  };

  const displayPos = computeExpectedPosition(playback, skew);

  return (
    <div className="th-host-controls">
      <div className="th-host-controls__label">⭐ Host Controls</div>

      {/* Source picker */}
      <div className="th-host-row">
        <input
          type="text"
          className="th-url-input"
          value={urlInput}
          onChange={(e) => setUrlInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleLoad()}
          placeholder="YouTube URL, video ID, or direct .mp4 link…"
        />
        <button className="th-btn th-btn--primary" onClick={handleLoad}>
          Load
        </button>
      </div>

      {/* Playback controls (only once a source is active) */}
      {playback.source_id && (
        <div className="th-host-row">
          <button
            className="th-btn th-btn--play"
            onClick={() => {
              const pos = getPos();
              if (playback.is_playing) onPause(pos);
              else onPlay(pos);
            }}
          >
            {playback.is_playing ? "⏸" : "▶"}
          </button>
          <span className="th-host-time">{formatTime(displayPos)}</span>
          <button
            className="th-btn"
            onClick={() => setShowSeek((s) => !s)}
          >
            ⏩ Seek
          </button>
          {showSeek && (
            <>
              <input
                type="number"
                className="th-seek-input"
                value={seekInput}
                onChange={(e) => setSeekInput(e.target.value)}
                placeholder="sec"
                min="0"
              />
              <button
                className="th-btn"
                onClick={() => {
                  const secs = parseFloat(seekInput);
                  if (Number.isFinite(secs) && secs >= 0) {
                    onSeek(secs);
                    setShowSeek(false);
                    setSeekInput("");
                  }
                }}
              >
                Go
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

// ── Emote bar ─────────────────────────────────────────────────────────────
function EmoteBar({
  onEmote,
  cooldownUntil,
}: {
  onEmote: (emote: string) => void;
  cooldownUntil: number;
}) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now() / 1000), 100);
    return () => clearInterval(id);
  }, []);

  const disabled = now < cooldownUntil;
  return (
    <div className="th-emote-bar" aria-label="Reactions">
      {EMOTE_OPTIONS.map((em) => (
        <button
          key={em}
          className="th-emote-btn"
          disabled={disabled}
          onClick={() => onEmote(em)}
          title={em}
          aria-label={em}
        >
          {em}
        </button>
      ))}
    </div>
  );
}

// ── Main exported component ───────────────────────────────────────────────
export function MovieTheater({
  session,
  onBack,
}: {
  session: Session;
  onBack: () => void;
}) {
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<TheaterState | null>(null);
  const [error, setError] = useState("");
  const [cosmetics, setCosmetics] = useState<TheaterCosmetics>(loadCosmetics);
  const [userInteracted, setUserInteracted] = useState(false);
  const [ytReady, setYtReady] = useState(false);
  const [cooldownUntil, setCooldownUntil] = useState(0);
  const [groupFlash, setGroupFlash] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const ytContainerRef = useRef<HTMLDivElement | null>(null);
  const ytPlayerRef = useRef<YTPlayerInstance | null>(null);
  const lastSourceRef = useRef<string | null>(null);
  const lastPlayingRef = useRef<boolean | null>(null);
  const flashTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // skewRef: server_now - client_now in seconds; corrects clock drift in position calc
  const skewRef = useRef<number>(0);

  // 3D cinema refs
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const cinemaRef = useRef<CinemaHandle | null>(null);

  const rc = useReconnect(
    () => doConnect(),
    () => setJoined(false),
  );

  // ── Send helpers ────────────────────────────────────────────────────────
  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  // ── WebSocket connect ───────────────────────────────────────────────────
  const doConnect = useCallback(() => {
    if (wsRef.current) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/theater`);
    wsRef.current = ws;

    ws.onopen = () => {
      const msg: Record<string, unknown> = {
        type: "join",
        name: session.username,
        cosmetics,
      };
      if (session.mock) msg.user_id = session.userId;
      else msg.token = session.accessToken;
      ws.send(JSON.stringify(msg));
      setJoined(true);
      setError("");
    };

    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data) as TheaterState & {
        type?: string;
        error?: string;
      };
      rc.onMessage(data);
      if (data.type === "error") {
        setError(data.error ?? "Unknown error");
        return;
      }
      if (data.server_now) skewRef.current = data.server_now - Date.now() / 1000;
      setState(data as TheaterState);
      setError("");
    };

    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setJoined(false);
    };

    ws.onerror = () => setError("Connection lost.");
  }, [session, cosmetics]); // eslint-disable-line

  // ── Cleanup on unmount ──────────────────────────────────────────────────
  useEffect(() => {
    return () => {
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch { /* ignore */ }
      try { ytPlayerRef.current?.destroy(); } catch { /* ignore */ }
      ytPlayerRef.current = null;
      cinemaRef.current?.dispose();
      cinemaRef.current = null;
    };
  }, []); // eslint-disable-line

  // ── Init 3D cinema after gate click ────────────────────────────────────
  useEffect(() => {
    const canvas = canvasRef.current;
    const video = videoRef.current;
    if (!userInteracted || !canvas || !video || cinemaRef.current) return;
    const handle = buildCinema(canvas, video);
    cinemaRef.current = handle;
    if (state) {
      handle.updatePlayers(state.players, state.you);
      handle.updatePlayback(state.playback, skewRef.current);
    }
  }, [userInteracted]); // eslint-disable-line

  // ── Sync players into 3D scene ──────────────────────────────────────────
  useEffect(() => {
    if (!state || !cinemaRef.current) return;
    cinemaRef.current.updatePlayers(state.players, state.you);
  }, [state?.players, state?.you]); // eslint-disable-line

  // ── Sync playback into 3D scene ─────────────────────────────────────────
  useEffect(() => {
    if (!state || !cinemaRef.current) return;
    cinemaRef.current.updatePlayback(state.playback, skewRef.current);
  }, [state?.playback]); // eslint-disable-line

  // ── Forward emotes into 3D scene ────────────────────────────────────────
  useEffect(() => {
    if (!state?.emotes?.length || !cinemaRef.current) return;
    for (const e of state.emotes) {
      cinemaRef.current.showEmote(e.pid, e.emote, e.id);
    }
  }, [state?.emotes]); // eslint-disable-line

  // ── Load YouTube API on mount (still needed for audio in YT mode) ─────────
  useEffect(() => {
    loadYouTubeAPI().then(() => {
      setYtReady(_ytState === "ready");
    });
  }, []);

  // ── Group reaction flash (≥4 emotes in last 1.5 s) ─────────────────────
  useEffect(() => {
    if (!state?.emotes?.length) return;
    const now = Date.now() / 1000;
    const recent = state.emotes.filter((e) => now - e.ts < 1.5);
    if (recent.length >= 4) {
      setGroupFlash(true);
      if (flashTimerRef.current) clearTimeout(flashTimerRef.current);
      flashTimerRef.current = setTimeout(() => setGroupFlash(false), 1300);
    }
  }, [state?.emotes]);

  // ── Create YT player after user clicks the gate ─────────────────────────
  useEffect(() => {
    if (!userInteracted || !ytReady || !ytContainerRef.current) return;
    if (ytPlayerRef.current) return;
    const pb = state?.playback;
    const videoId = pb?.source_type === "youtube" ? pb.source_id ?? undefined : undefined;
    const startAt = pb ? Math.floor(computeExpectedPosition(pb, skewRef.current)) : 0;

    try {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      ytPlayerRef.current = new (window as any).YT.Player(ytContainerRef.current, {
        width: "100%",
        height: "100%",
        videoId,
        playerVars: {
          autoplay: pb?.is_playing ? 1 : 0,
          controls: 0,
          modestbranding: 1,
          rel: 0,
          fs: 0,
          iv_load_policy: 3,
          start: videoId ? startAt : 0,
        },
        events: {
          onReady: (e: { target: YTPlayerInstance }) => {
            if (videoId && pb) {
              const pos = computeExpectedPosition(pb, skewRef.current);
              e.target.seekTo(pos, true);
              if (pb.is_playing) e.target.playVideo();
              else e.target.pauseVideo();
              lastPlayingRef.current = pb.is_playing;
              lastSourceRef.current = videoId;
            }
          },
        },
      });
    } catch (err) {
      console.error("[Theater] YT player init failed:", err);
    }
  }, [userInteracted, ytReady]); // eslint-disable-line

  // ── Sync source changes ─────────────────────────────────────────────────
  useEffect(() => {
    const player = ytPlayerRef.current;
    const pb = state?.playback;
    if (!player || !pb || pb.source_type !== "youtube" || !pb.source_id) return;
    if (pb.source_id === lastSourceRef.current) return;
    lastSourceRef.current = pb.source_id;
    const pos = Math.floor(computeExpectedPosition(pb, skewRef.current));
    try {
      player.loadVideoById(pb.source_id, pos);
      if (!pb.is_playing) player.pauseVideo();
    } catch { /* ignore */ }
  }, [state?.playback?.source_id]); // eslint-disable-line

  // ── Sync play/pause state changes ──────────────────────────────────────
  useEffect(() => {
    const player = ytPlayerRef.current;
    const pb = state?.playback;
    if (!player || !pb || !pb.source_id) return;
    if (pb.is_playing === lastPlayingRef.current) return;
    lastPlayingRef.current = pb.is_playing;
    try {
      if (pb.is_playing) player.playVideo();
      else player.pauseVideo();
    } catch { /* ignore */ }
  }, [state?.playback?.is_playing]); // eslint-disable-line

  // ── Drift correction every 2 s ─────────────────────────────────────────
  useEffect(() => {
    const id = setInterval(() => {
      const player = ytPlayerRef.current;
      const pb = state?.playback;
      if (!player || !pb || !pb.is_playing || !pb.source_id) return;
      try {
        const expected = computeExpectedPosition(pb, skewRef.current);
        const actual = player.getCurrentTime();
        if (Math.abs(actual - expected) > 1.0) player.seekTo(expected, true);
      } catch { /* ignore */ }
    }, 2000);
    return () => clearInterval(id);
  }, [state?.playback]); // eslint-disable-line

  // ── Event handlers ──────────────────────────────────────────────────────
  const handleGateEnter = () => {
    setUserInteracted(true);
    // If player already exists (edge case), try syncing immediately
    const pb = state?.playback;
    if (ytPlayerRef.current && pb?.is_playing) {
      try {
        ytPlayerRef.current.seekTo(computeExpectedPosition(pb, skewRef.current), true);
        ytPlayerRef.current.playVideo();
      } catch { /* ignore */ }
    }
  };

  const handleEmote = (emote: string) => {
    const now = Date.now() / 1000;
    if (now < cooldownUntil) return;
    setCooldownUntil(now + 2.0);
    send({ type: "emote", emote });
  };

  const handleSetSource = (type: "youtube" | "direct", id: string) => {
    lastSourceRef.current = null; // force reload
    send({ type: "set_source", source_type: type, source_id: id });
  };

  const handlePlay = (pos: number) => send({ type: "play", position: pos });
  const handlePause = (pos: number) => send({ type: "pause", position: pos });
  const handleSeek = (pos: number) => {
    send({ type: "seek", position: pos });
    try { ytPlayerRef.current?.seekTo(pos, true); } catch { /* ignore */ }
  };

  const updateCosmetics = (c: TheaterCosmetics) => {
    setCosmetics(c);
    saveCosmetics(c);
    if (joined) send({ type: "set_cosmetics", cosmetics: c });
  };

  // ── Join / cosmetics screen ─────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="th-join">
        <h1 className="th-join__title">🎬 Watch Party</h1>
        <p className="th-join__sub">
          Join a shared theater with friends and watch videos together in sync.
          Customise your silhouette, then take a seat.
        </p>

        <div className="th-preview">
          <SilhouetteSVG
            color={cosmetics.bodyColor}
            hat={cosmetics.hat}
            width={52}
          />
        </div>

        <div className="th-cosmetics">
          <div className="th-cosmetics__label">Silhouette Color</div>
          <div className="th-color-grid">
            {SEAT_COLORS.map((c) => (
              <div
                key={c.value}
                className={`th-color-swatch${cosmetics.bodyColor === c.value ? " th-color-swatch--sel" : ""}`}
                style={{
                  background: c.value,
                  borderColor:
                    cosmetics.bodyColor === c.value
                      ? "rgba(140,180,255,0.85)"
                      : "rgba(255,255,255,0.08)",
                }}
                title={c.label}
                role="button"
                tabIndex={0}
                onClick={() => updateCosmetics({ ...cosmetics, bodyColor: c.value })}
                onKeyDown={(e) =>
                  e.key === "Enter" &&
                  updateCosmetics({ ...cosmetics, bodyColor: c.value })
                }
              />
            ))}
          </div>

          <div className="th-cosmetics__label">Hat</div>
          <div className="th-hat-grid">
            {HAT_OPTIONS.map((h) => (
              <button
                key={h.value ?? "none"}
                className={`th-hat-btn${cosmetics.hat === h.value ? " th-hat-btn--sel" : ""}`}
                onClick={() => updateCosmetics({ ...cosmetics, hat: h.value })}
              >
                {h.label}
              </button>
            ))}
          </div>
        </div>

        <div className="th-join-btns">
          <button className="th-btn th-btn--primary" onClick={doConnect}>
            Enter the Theater 🍿
          </button>
          <button className="th-btn" onClick={onBack}>
            ← Back
          </button>
        </div>

        {error && <p className="th-error">⚠️ {error}</p>}
      </div>
    );
  }

  // ── Theater active view ─────────────────────────────────────────────────
  const isHost = state.you === state.host_pid;

  return (
    <div className="th-root">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}

      {/* Top bar */}
      <header className="th-topbar">
        <button className="th-back-btn" onClick={onBack}>
          ← Leave
        </button>
        <h1>🎬 Watch Party</h1>
        {state.playback.is_playing && (
          <span className="th-live-badge">LIVE</span>
        )}
        {isHost && <span className="th-host-badge">⭐ Host</span>}
        <span className="th-viewer-count">
          {state.players.length} viewer{state.players.length !== 1 ? "s" : ""}
        </span>
      </header>

      {/* Theater scene + bottom panel */}
      <div className="th-main">
        <div className="th-scene">
          {!userInteracted && <TheaterGate onEnter={handleGateEnter} />}
          {groupFlash && <div className="th-group-flash" aria-hidden />}

          {/* Hidden video element — fed into Three.js VideoTexture for direct sources */}
          <video
            ref={videoRef}
            crossOrigin="anonymous"
            playsInline
            preload="auto"
            style={{ display: "none" }}
          />

          {/* YouTube iframe — kept tiny/hidden for audio; cross-origin blocks 3D texture */}
          <div
            ref={ytContainerRef}
            className="th-yt-player"
            style={{ position: "absolute", width: 1, height: 1, opacity: 0, pointerEvents: "none" }}
          />

          {/* 3D cinema canvas */}
          <canvas ref={canvasRef} className="th-3d-canvas" />
        </div>

        <div className="th-bottom">
          <EmoteBar onEmote={handleEmote} cooldownUntil={cooldownUntil} />
          {isHost && (
            <HostControls
              playback={state.playback}
              ytPlayerRef={ytPlayerRef}
              skew={skewRef.current}
              onSetSource={handleSetSource}
              onPlay={handlePlay}
              onPause={handlePause}
              onSeek={handleSeek}
            />
          )}
        </div>
      </div>

      {error && <p className="th-error">⚠️ {error}</p>}
    </div>
  );
}
