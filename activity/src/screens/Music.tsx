import { useCallback, useEffect, useRef, useState } from "react";
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import type { Session } from "../discord";
import {
  getMusicState,
  musicControl,
  musicMove,
  musicQueue,
  musicRemove,
  musicSeek,
  proxyImg,
  type MusicQueueItem,
  type MusicState,
  type RadioState,
} from "../api";
import { RadioPanel } from "./RadioPanel";
import "./music.css";

// ── helpers ──────────────────────────────────────────────────────────────────

function fmtDur(secs?: number | null): string {
  if (!secs || secs <= 0) return "";
  const s = Math.floor(secs);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

function totalRuntime(items: MusicQueueItem[]): string {
  const secs = items.reduce((acc, q) => acc + (q.duration ?? 0), 0);
  return fmtDur(secs);
}

// ── Equalizer animation (now-playing indicator) ───────────────────────────────

function Equalizer({ active }: { active: boolean }) {
  return (
    <span className={`eq${active ? " eq-active" : ""}`} aria-hidden="true">
      <span className="eq-bar" />
      <span className="eq-bar" />
      <span className="eq-bar" />
      <span className="eq-bar" />
    </span>
  );
}


// ── Now-on-air card (radio owns the voice client, not the queue) ─────────────

/** Elapsed seconds into the mix, interpolated from the last poll so the
 *  readout ticks between the Music screen's 4-second refreshes. */
function useOnAirElapsed(radio: RadioState | undefined, live: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(id);
  }, [live]);
  if (!radio?.on_air || typeof radio.position !== "number") return 0;
  const measuredAt = radio.position_at ? radio.position_at * 1000 : now;
  return Math.max(0, radio.position + (now - measuredAt) / 1000);
}

function NowOnAir({ radio, paused }: { radio: RadioState; paused: boolean }) {
  const elapsed = useOnAirElapsed(radio, !paused);
  const dur = radio.duration ?? 0;
  // Mix stations tune in at a random offset, so this is "position in the
  // upload", not "how long you've been listening".
  const pct = dur > 0 ? Math.max(0, Math.min(100, (elapsed / dur) * 100)) : 0;
  const headline = radio.song || radio.mix_title || radio.station || "…";

  return (
    <>
      <div className="np-glass-inner">
        {radio.thumbnail
          ? <img className="np-art" src={proxyImg(radio.thumbnail) ?? undefined} alt="" />
          : <div className="np-art np-art-dial" aria-hidden="true">📻</div>}
        <div className="np-body">
          <div className="np-top-row">
            <Equalizer active={!paused} />
            <span className="np-state-badge">{paused ? "Paused" : "On air"}</span>
            <span className="np-station">{radio.station}</span>
          </div>
          <div className="np-title">{headline}</div>
          <div className="np-sub">
            {radio.song && radio.mix_title ? `${radio.mix_title} · ` : ""}
            {[radio.genre, radio.game].filter(Boolean).join(" · ")}
            {radio.tuned_by ? ` · tuned by ${radio.tuned_by}` : ""}
          </div>
          {radio.next_song && <div className="np-sub">Up next: {radio.next_song}</div>}
        </div>
      </div>
      {dur > 0 && (
        <div className="np-progress" aria-hidden="true">
          <div className="np-progress-fill" style={{ width: `${pct}%` }} />
        </div>
      )}
      {dur > 0 && (
        <div className="np-progress-times">
          <span>{fmtDur(elapsed)}</span>
          <span>{fmtDur(dur)}</span>
        </div>
      )}
    </>
  );
}

// ── Sortable queue row ────────────────────────────────────────────────────────

interface RowProps {
  id: string;
  index: number;
  item: MusicQueueItem;
  busy: boolean;
  isLast: boolean;
  onRemove: (idx: number) => void;
  overlay?: boolean;
}

function QueueRow({ id, index, item, busy, isLast, onRemove, overlay = false }: RowProps) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id });

  const style: React.CSSProperties = overlay
    ? {}
    : { transform: CSS.Transform.toString(transform), transition };

  return (
    <li
      ref={setNodeRef}
      style={style}
      className={`mq-row${isDragging ? " mq-dragging" : ""}${overlay ? " mq-overlay" : ""}`}
      aria-label={`Queue position ${index + 1}: ${item.title}`}
    >
      <span
        className="mq-handle"
        aria-hidden="true"
        {...attributes}
        {...listeners}
      >⠿</span>

      {item.thumbnail
        ? <img className="mq-thumb" src={proxyImg(item.thumbnail) ?? undefined} alt="" loading="lazy" />
        : <div className="mq-thumb mq-thumb-empty">🎵</div>}

      <div className="mq-info">
        <div className="mq-title">{item.title}</div>
        {(item.uploader || item.requested_by) && (
          <div className="mq-meta">
            {item.uploader && <span className="mq-uploader">{item.uploader}</span>}
            {item.requested_by && <span className="mq-by">· {item.requested_by}</span>}
          </div>
        )}
      </div>

      <div className="mq-right">
        {item.duration ? <span className="mq-dur">{fmtDur(item.duration)}</span> : null}
        <button
          className="mq-btn mq-remove"
          disabled={busy || isLast /* last item stays for now */ || false}
          title="Remove"
          aria-label={`Remove ${item.title}`}
          onClick={() => onRemove(index)}
        >✕</button>
      </div>
    </li>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export function Music({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [st, setSt] = useState<MusicState | null>(null);
  const [optimistic, setOptimistic] = useState<MusicQueueItem[] | null>(null);
  const [msg, setMsg] = useState("");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [displayPos, setDisplayPos] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [dragValue, setDragValue] = useState(0);
  const timer = useRef<number | null>(null);
  const tick = useRef<number | null>(null);
  const syncPos = useRef(0); // server position at last sync
  const syncAt = useRef(0); // wall-clock (ms) of last sync
  const playingRef = useRef(false); // whether playback is advancing

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  // Anchor the scrubber from freshly-polled state.
  function syncFromState(s: MusicState | null) {
    const c = s?.current;
    playingRef.current = !!(s?.playing && !s?.paused);
    if (c && typeof c.position === "number") {
      syncPos.current = c.position;
      syncAt.current = Date.now();
      if (!dragging) setDisplayPos(c.position);
    } else {
      syncPos.current = 0;
      syncAt.current = Date.now();
      if (!dragging) setDisplayPos(0);
    }
  }

  const refresh = useCallback(() => {
    getMusicState().then((s) => {
      setSt(s);
      setOptimistic(null);
      syncFromState(s);
    }).catch((e) => setMsg(String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    refresh();
    timer.current = window.setInterval(refresh, 4000);
    return () => { if (timer.current) window.clearInterval(timer.current); };
  }, [refresh]);

  async function queue(position: "next" | "end") {
    if (!query.trim()) return;
    const res = await musicQueue(query.trim(), position);
    if (!res.success) setMsg(res.reason ?? "failed");
    else {
      setMsg(`Added "${res.queued}" (${position === "next" ? "plays next" : "end of queue"})`);
      setQuery("");
      refresh();
    }
  }

  // Smoothly advance displayed position between 4-second server polls.
  useEffect(() => {
    tick.current = window.setInterval(() => {
      if (dragging || !playingRef.current) return;
      setDisplayPos(syncPos.current + (Date.now() - syncAt.current) / 1000);
    }, 250);
    return () => { if (tick.current) window.clearInterval(tick.current); };
  }, [dragging]);

  async function control(action: "pause" | "resume" | "skip" | "stop") {
    const res = await musicControl(action);
    if (!res.success) setMsg(res.reason ?? "failed");
    else { setMsg(""); setSt(res); syncFromState(res); }
  }

  async function seekTo(offset: number) {
    if (busy) return;
    setBusy(true);
    try {
      const res = await musicSeek(Math.max(0, Math.floor(offset)));
      if (!res.success) setMsg(res.reason ?? "Couldn't seek that track.");
      else {
        setMsg("");
        setSt(res);
        syncFromState(res);
        refresh();
      }
    } finally {
      setBusy(false);
    }
  }

  // Commit the dragged position once the user lets go of the slider.
  function commitDrag() {
    if (!dragging) return;
    const target = dragValue;
    setDragging(false);
    setDisplayPos(target); // hold the released position until the next poll
    void seekTo(target);
  }

  async function removeAt(idx: number) {
    if (busy) return;
    setBusy(true);
    try {
      const res = await musicRemove(idx);
      if (!res.success) setMsg(res.reason ?? "Couldn't remove that track.");
      else { setMsg(res.removed ? `Removed "${res.removed}"` : ""); setSt(res); setOptimistic(null); }
    } finally { setBusy(false); }
  }

  function handleDragStart(event: DragStartEvent) {
    setActiveId(String(event.active.id));
  }

  async function handleDragEnd(event: DragEndEvent) {
    setActiveId(null);
    const { active, over } = event;
    if (!over || active.id === over.id) return;

    const displayQueue = optimistic ?? (st?.queue ?? []);
    const fromIdx = displayQueue.findIndex((_, i) => String(i) === String(active.id));
    const toIdx = displayQueue.findIndex((_, i) => String(i) === String(over.id));
    if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return;

    // Optimistic update immediately.
    const reordered = arrayMove(displayQueue, fromIdx, toIdx);
    setOptimistic(reordered);

    if (busy) return;
    setBusy(true);
    try {
      const res = await musicMove(fromIdx, toIdx);
      if (!res.success) {
        setMsg(res.reason ?? "Couldn't move that track.");
        setOptimistic(null); // roll back
      } else {
        setMsg("");
        setSt(res);
        setOptimistic(null);
      }
    } finally { setBusy(false); }
  }

  const radio = st?.radio;
  // While the radio is on air it owns the voice client and the queue is
  // bypassed entirely, so the now-playing card and transport swap over to it.
  const onAir = !!radio?.on_air;
  const cur = onAir ? null : st?.current;
  const displayQueue = optimistic ?? (st?.queue ?? []);
  const runtime = totalRuntime(displayQueue);
  const activeItem = activeId !== null ? displayQueue[Number(activeId)] : null;

  return (
    <div className="bank music">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎵 Music</h1>
        <button onClick={refresh} aria-label="Refresh">↻</button>
      </header>

      {/* Now-playing glass card */}
      <section className={`np-glass${onAir ? " np-glass-radio" : ""}`}>
        {onAir ? (
          <NowOnAir radio={radio!} paused={!!st?.paused} />
        ) : cur ? (
          <>
            <div className="np-glass-inner">
              {cur.thumbnail && (
                <img className="np-art" src={proxyImg(cur.thumbnail) ?? undefined} alt="" />
              )}
              <div className="np-body">
                <div className="np-top-row">
                  <Equalizer active={!!(st?.playing && !st?.paused)} />
                  <span className="np-state-badge">
                    {st?.paused ? "Paused" : st?.playing ? "Playing" : "Stopped"}
                  </span>
                </div>
                <div className="np-title">{cur.title}</div>
                {cur.requested_by && <div className="np-sub">Queued by {cur.requested_by}</div>}
              </div>
            </div>
            {typeof cur.duration === "number" && cur.duration > 0 && (() => {
              const dur = cur.duration;
              const shown = dragging ? dragValue : Math.min(displayPos, dur);
              const pct = Math.max(0, Math.min(100, (shown / dur) * 100));
              const canSeek = !!st?.connected && !busy;
              return (
                <div className="np-seekbar">
                  <input
                    className="np-slider"
                    type="range"
                    min={0}
                    max={dur}
                    step={1}
                    value={Math.round(shown)}
                    disabled={!canSeek}
                    style={{ ["--np-pct" as string]: `${pct}%` }}
                    onChange={(e) => {
                      const v = Number(e.target.value);
                      setDragValue(v);
                      if (!dragging) setDragging(true);
                    }}
                    onPointerDown={() => setDragging(true)}
                    onPointerUp={commitDrag}
                    onMouseUp={commitDrag}
                    onTouchEnd={commitDrag}
                    onKeyUp={commitDrag}
                    aria-label="Seek"
                  />
                  <div className="np-times muted">
                    <span>{fmtDur(shown)}</span>
                    <span>{fmtDur(dur)}</span>
                  </div>
                </div>
              );
            })()}
          </>
        ) : (
          <p className="muted np-empty">
            {st?.connected ? "Nothing playing." : "Queue a track or tune the radio and the bot joins your voice channel."}
          </p>
        )}
      </section>

      {/* Playback controls */}
      <div className="cf-actions">
        {st?.paused
          ? <button disabled={!st?.connected} onClick={() => control("resume")}>▶ Resume</button>
          : <button disabled={!st?.connected} onClick={() => control("pause")}>⏸ Pause</button>}
        <button disabled={!st?.connected} onClick={() => control("skip")}>
          {onAir ? "⏭ Next in mix" : "⏭ Skip"}
        </button>
        <button disabled={!st?.connected} onClick={() => control("stop")}>
          {onAir ? "📻 Radio off" : "⏹ Stop"}
        </button>
      </div>
      {msg && <p className="muted music-msg">{msg}</p>}

      <RadioPanel
        state={st}
        onState={(s) => { setSt(s); syncFromState(s); }}
        onMessage={setMsg}
      />

      {/* Quick-add text input */}
      <h3 className="bank-h">Queue a track</h3>
      <section className="actions">
        <input
          placeholder="Song name or URL"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void queue("end"); }}
        />
        <button disabled={!query.trim()} onClick={() => void queue("next")}>Play next</button>
        <button disabled={!query.trim()} onClick={() => void queue("end")}>Add to queue</button>
      </section>
      {!st?.connected && <p className="muted">Tip: queueing will pull the bot into your voice channel.</p>}
      {onAir && <p className="muted">Queueing a track takes over from the radio.</p>}

      {/* Queue panel */}
      <div className="mq-header">
        <h3 className="bank-h mq-h3">
          Up next
          <span className="mq-count">{st?.queue_len ?? 0} {(st?.queue_len ?? 0) === 1 ? "track" : "tracks"}</span>
          {runtime && <span className="mq-runtime">{runtime}</span>}
        </h3>
      </div>

      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragStart={handleDragStart}
        onDragEnd={handleDragEnd}
      >
        <SortableContext
          items={displayQueue.map((_, i) => String(i))}
          strategy={verticalListSortingStrategy}
        >
          <ul className="mq-list" aria-label="Upcoming queue">
            {displayQueue.map((item, i) => (
              <QueueRow
                key={`${item.title}-${i}`}
                id={String(i)}
                index={i}
                item={item}
                busy={busy}
                isLast={false}
                onRemove={removeAt}
              />
            ))}
            {displayQueue.length === 0 && (
              <p className="muted">Queue is empty.</p>
            )}
          </ul>
        </SortableContext>

        <DragOverlay>
          {activeItem ? (
            <ul className="mq-list">
              <QueueRow
                id={activeId!}
                index={Number(activeId)}
                item={activeItem}
                busy={false}
                isLast={false}
                onRemove={() => {}}
                overlay
              />
            </ul>
          ) : null}
        </DragOverlay>
      </DndContext>

      <p className="muted music-footer">Controls affect the bot's live voice playback.</p>
    </div>
  );
}
