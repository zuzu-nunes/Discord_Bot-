// Daily Solitaire — seeded draw-1 Klondike on the card-table felt.
//
// Backend: utils/solitaire_game.py + cogs/activity_api.py
//   POST /api/games/solitaire/state {}      -> SolPayload
//   POST /api/games/solitaire/move  {spec}  -> SolPayload (400 on illegal move)
//   GET  /api/games/solitaire/leaderboard   -> { track, leaderboard: SolRow[] }
//
// Move spec shapes (engine `move(spec)` dispatcher):
//   { type: "draw" }
//   { type: "waste_to_tableau", tableau: t }
//   { type: "waste_to_foundation" }                 // foundation chosen by suit
//   { type: "tableau_to_tableau", from: f, to: t, count: n }
//   { type: "tableau_to_foundation", tableau: t }
//   { type: "foundation_to_tableau", suit: s, tableau: t }
//
// Interaction is click-based (no drag). We cannot edit api.ts, so a tiny local
// fetch helper below mirrors its auth pattern (Bearer when !mock; user_id in the
// body when mock; the GET still carries the Authorization header in real mode).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { flashWin } from "../../effects";
import "../../components/cardtable.css";
import "./solitaire.css";

// ── backend payload shapes (utils/solitaire_game.py state() + cog extras) ──
interface TableauPile {
  face_down: number;
  face_up: CardT[];
}
const SUITS = ["♠", "♥", "♦", "♣"] as const;
type Suit = (typeof SUITS)[number];

interface SolState {
  tableau: TableauPile[];
  waste_top: CardT | null;
  waste_count: number;
  stock_count: number;
  foundations: Record<Suit, CardT | null>;
  foundation_counts: Record<Suit, number>;
  move_count: number;
  recycle_count: number;
  won: boolean;
}
interface SolPayload extends SolState {
  success: boolean;
  stuck: boolean;
  // present only on the first daily win:
  reward?: number;
  new_balance?: number;
  audit_id?: string;
}
interface SolRow {
  user_id: number;
  username: string;
  best: number; // fewest moves
}

// ── local auth'd fetch (copies activity/src/api.ts pattern; api.ts is off-limits) ──
function authHeaders(session: Session): Record<string, string> {
  const h: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) h["Authorization"] = `Bearer ${session.accessToken}`;
  return h;
}
function bodyUser(session: Session): Record<string, unknown> {
  // Snowflake ids exceed JS safe-int range — send as STRING (bot parses w/ int()).
  return session.mock ? { user_id: session.userId } : {};
}

async function solPost(session: Session, path: string, body: Record<string, unknown>): Promise<SolPayload> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: authHeaders(session),
    body: JSON.stringify({ ...body, ...bodyUser(session) }),
  });
  // Engine returns 400 with {success:false, reason} for illegal moves.
  return res.json().catch(() => ({ success: false, reason: `HTTP ${res.status}` })) as Promise<SolPayload>;
}

async function solLeaderboard(session: Session): Promise<SolRow[]> {
  const res = await fetch(`/api/games/solitaire/leaderboard`, { headers: authHeaders(session) });
  const data = await res.json().catch(() => ({ leaderboard: [] }));
  return (data.leaderboard ?? []) as SolRow[];
}

// ── selection model ─────────────────────────────────────────────────────────
type Selection =
  | { kind: "waste" }
  | { kind: "tableau"; col: number; idx: number } // idx into pile.face_up (run = idx..end)
  | { kind: "foundation"; suit: Suit };

const isRed = (c: CardT) => c.suit === "♥" || c.suit === "♦";

export function Solitaire({ session, onBack }: { session: Session; onBack: () => void }) {
  const [state, setState] = useState<SolPayload | null>(null);
  const [sel, setSel] = useState<Selection | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [win, setWin] = useState<{ reward?: number; audit_id?: string } | null>(null);
  const [board, setBoard] = useState<SolRow[]>([]);
  const [showBoard, setShowBoard] = useState(false);
  const wonRef = useRef(false);

  const today = useMemo(() => new Date().toISOString().slice(0, 10), []);

  const apply = useCallback(
    (p: SolPayload, opts: { fromMove?: boolean } = {}) => {
      if (!p || p.success === false) {
        if (opts.fromMove) setError("That move isn't allowed.");
        return false;
      }
      setState(p);
      setSel(null);
      setError("");
      if (p.won && !wonRef.current) {
        wonRef.current = true;
        setWin({ reward: p.reward, audit_id: p.audit_id });
        flashWin();
        solLeaderboard(session).then(setBoard).catch(() => {});
      }
      return true;
    },
    [session],
  );

  // initial load
  useEffect(() => {
    let live = true;
    solPost(session, "/games/solitaire/state", {})
      .then((p) => {
        if (live) apply(p);
      })
      .catch(() => live && setError("Couldn't load today's deal."));
    return () => {
      live = false;
    };
  }, [session, apply]);

  async function doMove(spec: Record<string, unknown>) {
    if (busy || wonRef.current) return;
    setBusy(true);
    try {
      const p = await solPost(session, "/games/solitaire/move", { spec });
      apply(p, { fromMove: true });
    } catch {
      setError("Network error.");
    } finally {
      setBusy(false);
    }
  }

  function clearSel() {
    setSel(null);
    setError("");
  }

  // ── interaction helpers ────────────────────────────────────────────────
  function selectedBottomCard(): CardT | null {
    if (!state || !sel) return null;
    if (sel.kind === "waste") return state.waste_top;
    if (sel.kind === "foundation") return state.foundations[sel.suit];
    return state.tableau[sel.col].face_up[sel.idx] ?? null;
  }

  // Click the stock pile -> draw (or recycle when empty).
  function onStock() {
    clearSel();
    doMove({ type: "draw" });
  }

  // Click the waste top: select it (it's the only movable waste card).
  function onWaste() {
    if (!state?.waste_top) return;
    if (sel?.kind === "waste") {
      clearSel();
      return;
    }
    setSel({ kind: "waste" });
    setError("");
  }
  function onWasteDouble() {
    if (!state?.waste_top) return;
    doMove({ type: "waste_to_foundation" });
  }

  // Click a face-up tableau card: selects it + everything below it (a run).
  function onTableauCard(col: number, idx: number) {
    if (!state) return;
    if (sel) {
      // If something is already selected, treat this column as a destination.
      moveTo({ kind: "tableau-col", col });
      return;
    }
    setSel({ kind: "tableau", col, idx });
    setError("");
  }
  function onTableauCardDouble(col: number, idx: number) {
    if (!state) return;
    const pile = state.tableau[col];
    // Only the single top card can auto-go to a foundation.
    if (idx === pile.face_up.length - 1) doMove({ type: "tableau_to_foundation", tableau: col });
  }

  // Click an empty tableau column body -> destination.
  function onEmptyColumn(col: number) {
    if (sel) moveTo({ kind: "tableau-col", col });
  }

  // Click a foundation slot: as a destination, or select to pull back.
  function onFoundation(suit: Suit) {
    if (!state) return;
    if (sel) {
      moveTo({ kind: "foundation", suit });
      return;
    }
    if (state.foundations[suit]) {
      setSel({ kind: "foundation", suit });
      setError("");
    }
  }

  type Dest = { kind: "tableau-col"; col: number } | { kind: "foundation"; suit: Suit };

  function moveTo(dest: Dest) {
    if (!state || !sel) return;

    // Clicking the same selected pile cancels.
    if (
      dest.kind === "tableau-col" &&
      sel.kind === "tableau" &&
      sel.col === dest.col
    ) {
      clearSel();
      return;
    }
    if (dest.kind === "foundation" && sel.kind === "foundation" && sel.suit === dest.suit) {
      clearSel();
      return;
    }

    if (dest.kind === "foundation") {
      // Only single-card sources go to a foundation (suit chosen server-side).
      if (sel.kind === "waste") return doMove({ type: "waste_to_foundation" });
      if (sel.kind === "tableau") {
        const pile = state.tableau[sel.col];
        if (sel.idx === pile.face_up.length - 1) {
          return doMove({ type: "tableau_to_foundation", tableau: sel.col });
        }
        setError("Only the bottom card of a run can go to a foundation.");
        return;
      }
      return; // foundation -> foundation is a no-op
    }

    // dest is a tableau column
    const col = dest.col;
    if (sel.kind === "waste") return doMove({ type: "waste_to_tableau", tableau: col });
    if (sel.kind === "foundation")
      return doMove({ type: "foundation_to_tableau", suit: sel.suit, tableau: col });
    if (sel.kind === "tableau") {
      const pile = state.tableau[sel.col];
      const count = pile.face_up.length - sel.idx; // run from idx..end
      return doMove({ type: "tableau_to_tableau", from: sel.col, to: col, count });
    }
  }

  // "Auto ▶" — try every tableau-top -> foundation move once, in sequence.
  async function autoMove() {
    if (busy || !state || wonRef.current) return;
    setBusy(true);
    clearSel();
    try {
      // One pass over the 7 columns; re-read state between attempts so newly
      // exposed cards are considered (a column can yield more than once).
      for (let pass = 0; pass < 7; pass++) {
        let progressed = false;
        for (let col = 0; col < 7; col++) {
          const p = await solPost(session, "/games/solitaire/move", {
            spec: { type: "tableau_to_foundation", tableau: col },
          });
          if (p && p.success !== false) {
            setState(p);
            progressed = true;
            if (p.won && !wonRef.current) {
              wonRef.current = true;
              setWin({ reward: p.reward, audit_id: p.audit_id });
              flashWin();
              solLeaderboard(session).then(setBoard).catch(() => {});
              return;
            }
          }
        }
        if (!progressed) break;
      }
      setSel(null);
    } catch {
      setError("Network error.");
    } finally {
      setBusy(false);
    }
  }

  async function openLeaderboard() {
    setShowBoard(true);
    try {
      setBoard(await solLeaderboard(session));
    } catch {
      /* leave whatever's cached */
    }
  }

  // ── render helpers ──────────────────────────────────────────────────────
  function selClass(s: Selection): string {
    if (!sel) return "";
    if (sel.kind === "waste" && s.kind === "waste") return " sel";
    if (sel.kind === "foundation" && s.kind === "foundation" && sel.suit === s.suit) return " sel";
    if (
      sel.kind === "tableau" &&
      s.kind === "tableau" &&
      sel.col === s.col &&
      s.idx >= sel.idx
    )
      return " sel";
    return "";
  }

  function CardBack({ small }: { small?: boolean }) {
    return <span className={`sol-card sol-back${small ? " sm" : ""}`} aria-label="face-down card" />;
  }

  if (!state) {
    return (
      <div className="sol-root">
        <div className="sol-bar">
          <button className="sol-btn" onClick={onBack}>
            ← Back
          </button>
        </div>
        <p className="sol-loading">{error || "Dealing today's hand…"}</p>
      </div>
    );
  }

  const selectedCard = selectedBottomCard();

  return (
    <div className="sol-root">
      {/* HUD */}
      <div className="sol-bar">
        <button className="sol-btn" onClick={onBack}>
          ← Back
        </button>
        <div className="sol-hud">
          <span className="sol-stat">Moves {state.move_count}</span>
          <span className="sol-stat">Recycles {state.recycle_count}</span>
          <span className="sol-deal">Daily deal — {today}</span>
        </div>
        <button className="sol-btn" onClick={openLeaderboard} title="Today's fewest moves">
          🏆
        </button>
      </div>

      <div className="card-table sol-table">
        <div className="card-table__felt sol-felt">
          {/* Top row: stock + waste | foundations */}
          <div className="sol-top">
            <div className="sol-stock-area">
              <button
                className="sol-slot sol-stock"
                onClick={onStock}
                disabled={busy}
                title={state.stock_count > 0 ? "Draw" : "Recycle waste"}
              >
                {state.stock_count > 0 ? (
                  <>
                    <CardBack />
                    <span className="sol-count">{state.stock_count}</span>
                  </>
                ) : (
                  <span className="sol-recycle">↻</span>
                )}
              </button>

              <div
                className={`sol-slot sol-waste${selClass({ kind: "waste" })}`}
                onClick={onWaste}
                onDoubleClick={onWasteDouble}
                role="button"
                tabIndex={0}
              >
                {state.waste_top ? (
                  <PlayingCard card={state.waste_top} />
                ) : (
                  <span className="sol-empty">∅</span>
                )}
              </div>
            </div>

            <div className="sol-foundations">
              {SUITS.map((suit) => {
                const top = state.foundations[suit];
                return (
                  <div
                    key={suit}
                    className={`sol-slot sol-foundation${isRed({ rank: "", suit }) ? " red" : ""}${selClass({ kind: "foundation", suit })}`}
                    onClick={() => onFoundation(suit)}
                    role="button"
                    tabIndex={0}
                    title={`${suit} foundation`}
                  >
                    {top ? <PlayingCard card={top} /> : <span className="sol-suit-ghost">{suit}</span>}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Tableau: 7 fanned columns */}
          <div className="sol-tableau">
            {state.tableau.map((pile, col) => {
              const empty = pile.face_down === 0 && pile.face_up.length === 0;
              return (
                <div
                  key={col}
                  className={`sol-col${empty ? " empty" : ""}`}
                  onClick={empty ? () => onEmptyColumn(col) : undefined}
                >
                  {empty && <span className="sol-empty-col">＋</span>}
                  {Array.from({ length: pile.face_down }).map((_, i) => (
                    <div key={`d${i}`} className="sol-stacked">
                      <CardBack small />
                    </div>
                  ))}
                  {pile.face_up.map((card, idx) => (
                    <div
                      key={`u${idx}-${card.rank}${card.suit}`}
                      className={`sol-stacked sol-up${selClass({ kind: "tableau", col, idx })}`}
                      onClick={() => onTableauCard(col, idx)}
                      onDoubleClick={() => onTableauCardDouble(col, idx)}
                      role="button"
                      tabIndex={0}
                    >
                      <PlayingCard card={card} />
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Controls */}
      <div className="sol-controls">
        <button className="sol-btn primary" onClick={autoMove} disabled={busy || state.won}>
          Auto ▶
        </button>
        {sel && selectedCard && (
          <span className="sol-selnote">
            Selected {selectedCard.rank}
            {selectedCard.suit} — tap a destination
            <button className="sol-link" onClick={clearSel}>
              Cancel
            </button>
          </span>
        )}
        {error && <span className="sol-error">{error}</span>}
      </div>

      {/* Stuck banner */}
      {state.stuck && !state.won && (
        <div className="sol-stuck" role="status">
          No moves left — this deal is dead. It happens 🤷
        </div>
      )}

      {/* Win overlay: cascade + reward + leaderboard */}
      {win && (
        <div className="sol-winwrap" role="dialog" aria-label="You won">
          <div className="sol-cascade" aria-hidden="true">
            {Array.from({ length: 16 }).map((_, i) => (
              <span key={i} className="sol-bouncer" style={{ left: `${(i / 16) * 100}%`, animationDelay: `${i * 0.06}s` }}>
                🂡
              </span>
            ))}
          </div>
          <div className="sol-wincard">
            <h2>You cleared the deal! 🎉</h2>
            {typeof win.reward === "number" && (
              <p className="sol-reward">
                +{win.reward.toLocaleString()} Bucks
                {win.audit_id && <span className="sol-receipt"> 🧾 {win.audit_id}</span>}
              </p>
            )}
            <p className="sol-winmoves">{state.move_count} moves</p>
            <LeaderTable rows={board} meId={session.userId} />
            <div className="sol-winbtns">
              <button className="sol-btn" onClick={onBack}>
                ← Back to arcade
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Leaderboard popover (anytime) */}
      {showBoard && !win && (
        <div className="sol-winwrap" role="dialog" aria-label="Leaderboard" onClick={() => setShowBoard(false)}>
          <div className="sol-wincard" onClick={(e) => e.stopPropagation()}>
            <h2>🏆 Fewest moves today</h2>
            <LeaderTable rows={board} meId={session.userId} />
            <div className="sol-winbtns">
              <button className="sol-btn" onClick={() => setShowBoard(false)}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function LeaderTable({ rows, meId }: { rows: SolRow[]; meId: string }) {
  if (!rows.length) return <p className="sol-noboard">No completions yet today — be the first!</p>;
  return (
    <table className="sol-board">
      <thead>
        <tr>
          <th>#</th>
          <th>Player</th>
          <th>Moves</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={r.user_id} className={String(r.user_id) === meId ? "me" : ""}>
            <td>{i + 1}</td>
            <td>{r.username}</td>
            <td>{r.best}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
