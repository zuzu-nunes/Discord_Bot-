import { useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { ChipStack } from "../../components/ChipStack";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./battleship.css";

// ── fleet definition (must match utils/battleship_game.py FLEET) ──────────
const GRID = 10;
const FLEET: { key: string; name: string; length: number }[] = [
  { key: "carrier", name: "Carrier", length: 5 },
  { key: "battleship", name: "Battleship", length: 4 },
  { key: "cruiser", name: "Cruiser", length: 3 },
  { key: "submarine", name: "Submarine", length: 3 },
  { key: "destroyer", name: "Destroyer", length: 2 },
];
const COL_LABELS = "ABCDEFGHIJ".split("");

// ── server-sent state shapes (utils/battleship_game.state_for + cog extras) ─
type Cell = "ship" | "hit" | "miss" | "sunk" | null;
type Phase = "waiting" | "placement" | "battle" | "gameover";

interface FleetStatus {
  key: string;
  name: string;
  length: number;
  hits: number;
  sunk: boolean;
}
interface LastShot {
  by: string;
  row: number;
  col: number;
  hit: boolean;
  sunk: string | null;
}
interface SettleInfo {
  net: number;
  outcome: string;
  audit_id?: string;
}
interface WaitingState {
  phase: "waiting";
  you: string;
  players: string[];
  stake: number;
  pot: number;
  settle?: SettleInfo | null;
}
interface GameStateMsg {
  phase: Exclude<Phase, "waiting">;
  you: string;
  your_name: string;
  opponent: string | null;
  opponent_name: string | null;
  your_board: Cell[][];
  enemy_board: Cell[][];
  your_fleet: FleetStatus[];
  enemy_fleet_sunk: { key: string; name: string }[];
  placed: Record<string, boolean>;
  turn: string | null;
  your_turn: boolean;
  last_shot: LastShot | null;
  winner: string | null;
  log: string[];
  stake: number;
  pot: number;
  settle?: SettleInfo | null;
}
type BSState = WaitingState | GameStateMsg;
type ErrorMsg = { type: "error"; error: string };

function isWaiting(s: BSState): s is WaitingState {
  return s.phase === "waiting";
}

// ── local placement model ─────────────────────────────────────────────────
interface PlacedShip {
  key: string;
  name: string;
  length: number;
  row: number;
  col: number;
  dir: "h" | "v";
}

function shipCells(row: number, col: number, length: number, dir: "h" | "v"): [number, number][] {
  const out: [number, number][] = [];
  for (let i = 0; i < length; i++) {
    out.push(dir === "h" ? [row, col + i] : [row + i, col]);
  }
  return out;
}
function inBounds(r: number, c: number): boolean {
  return r >= 0 && r < GRID && c >= 0 && c < GRID;
}

const prefersReducedMotion = () =>
  typeof window !== "undefined" &&
  !!window.matchMedia &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function Battleship({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<BSState | null>(null);
  const [error, setError] = useState("");

  // placement-phase local state
  const [placed, setPlaced] = useState<PlacedShip[]>([]);
  const [activeShip, setActiveShip] = useState<string | null>(null);
  const [dir, setDir] = useState<"h" | "v">("h");
  const [hover, setHover] = useState<[number, number] | null>(null);

  // shot theatre
  const [target, setTarget] = useState<[number, number] | null>(null);
  const [sunkBanner, setSunkBanner] = useState<string | null>(null);

  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const reduced = useMemo(prefersReducedMotion, []);
  const lastShotSigRef = useRef<string>("");
  const settledRef = useRef(false);

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  const rc = useReconnect(() => connect(), () => setJoined(false));

  // ── connection ───────────────────────────────────────────────────────
  function connect() {
    if (wsRef.current) return; // one socket per instance — block double-join
    const s = parseInt(stake, 10);
    if (!Number.isFinite(s) || s <= 0) {
      setError("Enter a positive stake.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/battleship`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", stake: s, name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data) as BSState | ErrorMsg;
      rc.onMessage(data);
      if ("type" in data && data.type === "error") {
        setError(data.error);
        return;
      }
      setError("");
      const next = data as BSState;
      // Wallet pill: your stake is at risk until the pot settles (you're always a seated dueler here).
      const settle = next.settle ?? null;
      syncWallet(
        next.phase !== "gameover" && !settle ? -(next.stake ?? 0) : null,
        settle?.audit_id ?? (next.phase === "gameover" ? "over" : null),
      );
      setState(next);
      if (!isWaiting(next)) handleGameUpdate(next);
    };
    ws.onclose = () => { wsRef.current = null; if (!rc.onClose()) setJoined(false); };
    ws.onerror = () => setError("Connection error");
  }

  function handleGameUpdate(next: GameStateMsg) {
    // Shot theatre: play crosshair/splash/explosion when a NEW shot lands.
    if (next.last_shot) {
      const sig = `${next.last_shot.by}:${next.last_shot.row}:${next.last_shot.col}`;
      if (sig !== lastShotSigRef.current) {
        lastShotSigRef.current = sig;
        if (!reduced) {
          setTarget([next.last_shot.row, next.last_shot.col]);
          window.setTimeout(() => setTarget(null), 900);
        }
        // Banner only when YOU sink an enemy ship (your shot).
        if (next.last_shot.sunk && next.last_shot.by === next.you) {
          setSunkBanner(`SUNK enemy ${next.last_shot.sunk}!`);
          window.setTimeout(() => setSunkBanner(null), 1800);
        }
      }
    }
    // Settle celebration (once).
    if (next.phase === "gameover" && next.settle && !settledRef.current) {
      settledRef.current = true;
      const won = next.settle.outcome === "win";
      celebrate(won ? true : next.settle.net < 0 ? false : null);
    }
  }

  // leave on unmount
  useEffect(() => {
    return () => {
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // rotate via R key during placement
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "r" || e.key === "R") setDir((d) => (d === "h" ? "v" : "h"));
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function leaveGame() {
    rc.markLeaving();
    try {
      send({ type: "leave" });
      wsRef.current?.close();
    } catch {
      /* ignore */
    }
    onBack();
  }

  // ── placement helpers ──────────────────────────────────────────────────
  const occupied = useMemo(() => {
    const set = new Set<string>();
    for (const p of placed) {
      for (const [r, c] of shipCells(p.row, p.col, p.length, p.dir)) set.add(`${r},${c}`);
    }
    return set;
  }, [placed]);

  function previewCells(): { cells: Set<string>; valid: boolean } {
    if (!activeShip || !hover) return { cells: new Set(), valid: true };
    const ship = FLEET.find((f) => f.key === activeShip)!;
    const cells = shipCells(hover[0], hover[1], ship.length, dir);
    let valid = true;
    const set = new Set<string>();
    for (const [r, c] of cells) {
      if (!inBounds(r, c) || occupied.has(`${r},${c}`)) valid = false;
      set.add(`${r},${c}`);
    }
    return { cells: set, valid };
  }

  function placeAt(row: number, col: number) {
    if (!activeShip) return;
    const ship = FLEET.find((f) => f.key === activeShip)!;
    const cells = shipCells(row, col, ship.length, dir);
    for (const [r, c] of cells) {
      if (!inBounds(r, c) || occupied.has(`${r},${c}`)) return;
    }
    setPlaced((prev) => [
      ...prev,
      { key: ship.key, name: ship.name, length: ship.length, row, col, dir },
    ]);
    // auto-advance to next unplaced ship
    const remaining = FLEET.filter(
      (f) => f.key !== ship.key && !placed.some((p) => p.key === f.key),
    );
    setActiveShip(remaining.length ? remaining[0].key : null);
  }

  function removeShip(key: string) {
    setPlaced((prev) => prev.filter((p) => p.key !== key));
    if (!activeShip) setActiveShip(key);
  }

  function localAutoPlace() {
    // Local random layout, then user confirms. (Falls back to server autoplace
    // button which sends immediately.)
    const occ = new Set<string>();
    const out: PlacedShip[] = [];
    const sorted = [...FLEET].sort((a, b) => b.length - a.length);
    for (const ship of sorted) {
      for (let tries = 0; tries < 500; tries++) {
        const d: "h" | "v" = Math.random() < 0.5 ? "h" : "v";
        const row = d === "h" ? Math.floor(Math.random() * GRID) : Math.floor(Math.random() * (GRID - ship.length + 1));
        const col = d === "h" ? Math.floor(Math.random() * (GRID - ship.length + 1)) : Math.floor(Math.random() * GRID);
        const cells = shipCells(row, col, ship.length, d);
        if (cells.some(([r, c]) => occ.has(`${r},${c}`))) continue;
        cells.forEach(([r, c]) => occ.add(`${r},${c}`));
        out.push({ key: ship.key, name: ship.name, length: ship.length, row, col, dir: d });
        break;
      }
    }
    setPlaced(out);
    setActiveShip(null);
  }

  function confirmFleet() {
    if (placed.length !== FLEET.length) return;
    send({
      type: "place",
      ships: placed.map((p) => ({ ship: p.key, row: p.row, col: p.col, dir: p.dir })),
    });
  }

  function fire(row: number, col: number) {
    send({ type: "fire", row, col });
  }

  // ── render: join splash ────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="bs-game">
        <div className="bs-ocean" aria-hidden="true" />
        <div className="bs-splash">
          <div className="bs-splash-card">
            <h1 className="bs-title">🚢 Battleship</h1>
            <p className="bs-subtitle">Winner takes the pot</p>
            <p className="bs-blurb">
              Ante up and duel one rival on the high seas. Place your fleet of five,
              then fire blind across the waves. Sink every enemy ship to scoop the
              entire pot — lose your last hull and your stake goes down with it.
            </p>
            <label className="bs-field">
              Stake (Bucks)
              <input type="number" value={stake} onChange={(e) => setStake(e.target.value)} />
            </label>
            <button className="bs-btn bs-btn--primary" onClick={connect}>
              Set sail
            </button>
            <button className="bs-btn bs-btn--link" onClick={onBack}>
              ← Back
            </button>
            {error && <p className="bs-error">⚠️ {error}</p>}
          </div>
        </div>
      </div>
    );
  }

  // ── render: waiting for opponent ───────────────────────────────────────
  if (isWaiting(state)) {
    return (
      <div className="bs-game">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <div className="bs-ocean" aria-hidden="true" />
        <header className="bs-topbar">
          <button className="bs-btn bs-btn--ghost" onClick={leaveGame}>← Leave</button>
          <h1>🚢 Battleship</h1>
          <span className="bs-pot"><ChipStack amount={state.pot} /> Pot {state.pot.toLocaleString()}</span>
        </header>
        <div className="bs-status">
          <span className="bs-spinner" aria-hidden="true" />
          Waiting for an opponent to ante {state.stake.toLocaleString()}…
        </div>
        <InviteButton session={session} />
        {error && <p className="bs-error">⚠️ {error}</p>}
      </div>
    );
  }

  // ── in-game (placement / battle / gameover) ────────────────────────────
  const g = state;
  const preview = g.phase === "placement" ? previewCells() : { cells: new Set<string>(), valid: true };

  return (
    <div className="bs-game">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <div className="bs-ocean" aria-hidden="true" />

      <header className="bs-topbar">
        <button className="bs-btn bs-btn--ghost" onClick={leaveGame}>← Leave</button>
        <h1>🚢 Battleship</h1>
        <span className="bs-pot"><ChipStack amount={g.pot} /> Pot {g.pot.toLocaleString()}</span>
      </header>

      {/* turn / phase indicator */}
      {g.phase === "battle" && (
        <div className={`bs-status ${g.your_turn ? "bs-status--you" : ""}`}>
          {g.your_turn
            ? "🎯 Your turn — fire on the TARGETING grid"
            : (
              <>
                <span className="bs-spinner" aria-hidden="true" />
                {g.opponent_name ?? "Opponent"} is taking aim…
              </>
            )}
        </div>
      )}
      {g.phase === "placement" && (
        <div className="bs-status">
          {g.placed[g.you]
            ? (
              <>
                <span className="bs-spinner" aria-hidden="true" />
                Fleet locked in — waiting for {g.opponent_name ?? "opponent"}…
              </>
            )
            : "Deploy your fleet — pick a ship, then click the sea to place it."}
        </div>
      )}

      {/* ── placement dock ── */}
      {g.phase === "placement" && !g.placed[g.you] && (
        <div className="bs-dock">
          <p className="bs-dock-hint">
            Select a ship below, click a cell on YOUR WATERS to drop it. Press <b>R</b> or the rotate
            button to flip orientation ({dir === "h" ? "horizontal" : "vertical"}). Click a placed ship to remove it.
          </p>
          <div className="bs-dock-ships">
            {FLEET.map((f) => {
              const isPlaced = placed.some((p) => p.key === f.key);
              return (
                <button
                  key={f.key}
                  className={`bs-dock-ship ${activeShip === f.key ? "bs-dock-ship--active" : ""} ${isPlaced ? "bs-dock-ship--placed" : ""}`}
                  disabled={isPlaced}
                  onClick={() => setActiveShip(f.key)}
                >
                  <span className="bs-dock-silhouette">
                    {Array.from({ length: f.length }, (_, i) => <span key={i} />)}
                  </span>
                  {f.name}
                </button>
              );
            })}
          </div>
          <div className="bs-dock-actions">
            <button className="bs-btn" onClick={() => setDir((d) => (d === "h" ? "v" : "h"))}>
              ↻ Rotate ({dir.toUpperCase()})
            </button>
            <button className="bs-btn" onClick={localAutoPlace}>🎲 Auto-place</button>
            <button
              className="bs-btn bs-btn--gold"
              disabled={placed.length !== FLEET.length}
              onClick={confirmFleet}
            >
              ✓ Confirm fleet
            </button>
          </div>
        </div>
      )}

      {/* ── boards ── */}
      <div className="bs-boards">
        {/* YOUR WATERS */}
        <div className="bs-board-col">
          <div className="bs-board-title">
            <span>Your Waters</span>
            {g.phase === "battle" && <span className="bs-muted">{g.your_name}</span>}
          </div>
          <Grid
            board={ownBoard(g, occupied)}
            clickable={g.phase === "placement" && !g.placed[g.you] && (!!activeShip || placed.length > 0)}
            previewCells={preview.cells}
            previewValid={preview.valid}
            onHover={(r, c) => setHover([r, c])}
            onLeave={() => setHover(null)}
            onClick={(r, c) => {
              if (g.phase !== "placement" || g.placed[g.you]) return;
              const key = `${r},${c}`;
              const ship = placed.find((p) =>
                shipCells(p.row, p.col, p.length, p.dir).some(([rr, cc]) => `${rr},${cc}` === key),
              );
              if (ship) removeShip(ship.key);
              else placeAt(r, c);
            }}
            targetCell={g.phase === "battle" && target && g.last_shot?.by !== g.you ? target : null}
            shotKind={g.last_shot && g.last_shot.by !== g.you ? (g.last_shot.hit ? "hit" : "miss") : null}
          />
          <FleetPanel title="Your Fleet" fleet={g.your_fleet} />
        </div>

        {/* TARGETING (only after placement) */}
        {g.phase !== "placement" && (
          <div className="bs-board-col">
            <div className={`bs-board-title ${g.your_turn && g.phase === "battle" ? "bs-board-title--active" : ""}`}>
              <span>Targeting</span>
              {g.opponent_name && <span className="bs-muted">{g.opponent_name}</span>}
            </div>
            <Grid
              board={g.enemy_board}
              clickable={g.phase === "battle" && g.your_turn}
              onClick={(r, c) => {
                if (g.phase !== "battle" || !g.your_turn) return;
                if (g.enemy_board[r][c]) return; // already fired
                fire(r, c);
              }}
              targetCell={target && g.last_shot?.by === g.you ? target : null}
              shotKind={g.last_shot && g.last_shot.by === g.you ? (g.last_shot.hit ? "hit" : "miss") : null}
            />
            <EnemyFleetPanel sunk={g.enemy_fleet_sunk} />
          </div>
        )}
      </div>

      {/* ── gameover ── */}
      {g.phase === "gameover" && (
        <div className="bs-over">
          <div className={`bs-over-banner ${g.winner === g.you ? "bs-over-banner--won" : "bs-over-banner--lost"}`}>
            {g.winner === g.you ? "🏆 Victory at sea!" : "💀 Fleet destroyed"}
          </div>
          {g.settle && (
            <div className={`bs-settle-line ${g.settle.outcome === "win" ? "bs-settle-line--win" : "bs-settle-line--loss"}`}>
              {g.settle.net >= 0 ? "+" : ""}{g.settle.net.toLocaleString()} Bucks
              {g.settle.audit_id ? ` · #${g.settle.audit_id}` : ""}
            </div>
          )}
          <div className="bs-over-actions">
            <button className="bs-btn bs-btn--gold" onClick={() => send({ type: "play_again" })}>
              ↩ Play again (same group)
            </button>
            <button className="bs-btn bs-btn--primary" onClick={leaveGame}>← Leave</button>
          </div>
        </div>
      )}

      {/* battle log */}
      {g.log.length > 0 && (
        <ul className="bs-log">
          {g.log.slice(-8).map((l, i) => <li key={i}>{l}</li>)}
        </ul>
      )}

      {/* sunk banner */}
      {sunkBanner && <div className="bs-sunk-banner">💥 {sunkBanner}</div>}

      {error && <p className="bs-error">⚠️ {error}</p>}
    </div>
  );
}

// ── derive "your waters" board with local placement overlay ───────────────
function ownBoard(g: GameStateMsg, occupied: Set<string>): Cell[][] {
  // During placement (before confirm) use local placed ships; afterwards the
  // server-authoritative your_board.
  if (g.phase === "placement" && !g.placed[g.you]) {
    const board: Cell[][] = Array.from({ length: GRID }, () => Array<Cell>(GRID).fill(null));
    for (let r = 0; r < GRID; r++) {
      for (let c = 0; c < GRID; c++) {
        if (occupied.has(`${r},${c}`)) board[r][c] = "ship";
      }
    }
    return board;
  }
  return g.your_board;
}

// ── grid component ────────────────────────────────────────────────────────
function Grid({
  board,
  clickable,
  onClick,
  onHover,
  onLeave,
  targetCell,
  shotKind,
  previewCells,
  previewValid = true,
}: {
  board: Cell[][];
  clickable: boolean;
  onClick?: (r: number, c: number) => void;
  onHover?: (r: number, c: number) => void;
  onLeave?: () => void;
  targetCell?: [number, number] | null;
  shotKind?: "hit" | "miss" | null;
  previewCells?: Set<string>;
  previewValid?: boolean;
}) {
  return (
    <div className="bs-grid-wrap">
      <div className="bs-corner" />
      <div className="bs-col-labels">
        {COL_LABELS.map((l) => <div key={l} className="bs-axis">{l}</div>)}
      </div>
      <div className="bs-row-labels">
        {Array.from({ length: GRID }, (_, i) => <div key={i} className="bs-axis">{i + 1}</div>)}
      </div>
      <div className="bs-grid" onMouseLeave={onLeave}>
        {board.map((rowArr, r) =>
          rowArr.map((cell, c) => {
            const isTarget = !!targetCell && targetCell[0] === r && targetCell[1] === c;
            const cls = ["bs-cell"];
            if (cell === "ship") cls.push("bs-cell--ship");
            else if (cell === "hit") cls.push("bs-cell--hit");
            else if (cell === "sunk") cls.push("bs-cell--sunk");
            else if (cell === "miss") cls.push("bs-cell--miss");
            if (clickable && !cell) cls.push("bs-cell--clickable");
            if (cell === "ship" && clickable) cls.push("bs-cell--placed");
            if (previewCells?.has(`${r},${c}`)) {
              cls.push(previewValid ? "bs-cell--preview" : "bs-cell--preview-bad");
            }
            if (isTarget) {
              cls.push("bs-cell--target");
              if (shotKind === "hit") cls.push("bs-shake");
              else if (shotKind === "miss") cls.push("bs-splash-fx");
            }
            return (
              <div
                key={`${r}-${c}`}
                className={cls.join(" ")}
                onClick={clickable ? () => onClick?.(r, c) : undefined}
                onMouseEnter={onHover ? () => onHover(r, c) : undefined}
                role={clickable ? "button" : undefined}
                aria-label={`${COL_LABELS[c]}${r + 1}`}
              >
                {cell === "hit" ? "💥" : cell === "sunk" ? "🔥" : ""}
              </div>
            );
          }),
        )}
      </div>
    </div>
  );
}

// ── fleet status sidebar (your ships with hit pips) ───────────────────────
function FleetPanel({ title, fleet }: { title: string; fleet: FleetStatus[] }) {
  if (!fleet.length) return null;
  return (
    <div className="bs-fleet">
      <div className="bs-fleet-title">{title}</div>
      {fleet.map((s) => (
        <div key={s.key} className={`bs-fleet-row ${s.sunk ? "bs-fleet-row--sunk" : ""}`}>
          <span className="bs-fleet-name">{s.name}</span>
          <span className="bs-pips">
            {Array.from({ length: s.length }, (_, i) => (
              <span key={i} className={`bs-pip ${i < s.hits ? "bs-pip--hit" : ""}`} />
            ))}
          </span>
          {s.sunk && <span className="bs-fleet-sunk-tag">💀</span>}
        </div>
      ))}
    </div>
  );
}

// ── enemy fleet sunk tracker (we don't know enemy hull layout, only sinks) ─
function EnemyFleetPanel({ sunk }: { sunk: { key: string; name: string }[] }) {
  const sunkKeys = new Set(sunk.map((s) => s.key));
  return (
    <div className="bs-fleet">
      <div className="bs-fleet-title">Enemy Fleet ({sunk.length}/{FLEET.length} sunk)</div>
      {FLEET.map((f) => {
        const isSunk = sunkKeys.has(f.key);
        return (
          <div key={f.key} className={`bs-fleet-row ${isSunk ? "bs-fleet-row--sunk" : ""}`}>
            <span className="bs-fleet-name">{f.name}</span>
            <span className="bs-dock-silhouette">
              {Array.from({ length: f.length }, (_, i) => <span key={i} />)}
            </span>
            {isSunk && <span className="bs-fleet-sunk-tag">💀</span>}
          </div>
        );
      })}
    </div>
  );
}
