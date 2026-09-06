import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { wordleGuess, wordleState, wordleLeaderboard, type WordleRow, type WordleTileState, type WordleLbEntry } from "../../api";
import { celebrate } from "../../effects";
import { Avatar } from "../../components/Avatar";
import "./wordle.css";

const STATE_EMOJI: Record<WordleTileState, string> = { correct: "🟩", present: "🟨", absent: "⬛" };

const MAX_GUESSES = 6;
const WORD_LEN = 5;
const FLIP_STAGGER_MS = 280;
const FLIP_DURATION_MS = 360;

const KEY_ROWS = [
  ["Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P"],
  ["A", "S", "D", "F", "G", "H", "J", "K", "L"],
  ["ENTER", "Z", "X", "C", "V", "B", "N", "M", "BACK"],
];

// best-known state per letter; correct beats present beats absent.
const STATE_RANK: Record<WordleTileState, number> = { correct: 3, present: 2, absent: 1 };

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined"
    && window.matchMedia
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function Wordle({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  // Committed, scored rows from the server.
  const [rows, setRows] = useState<WordleRow[]>([]);
  // The row currently being typed (letters only, not yet submitted).
  const [current, setCurrent] = useState("");
  const [done, setDone] = useState(false);
  const [won, setWon] = useState(false);
  const [answer, setAnswer] = useState<string | null>(null);
  const [reward, setReward] = useState<number | null>(null);
  const [auditId, setAuditId] = useState<string | null>(null);
  const [status, setStatus] = useState("Loading today's puzzle…");
  const [loaded, setLoaded] = useState(false);
  // Index of the row currently playing its flip animation (-1 = none). Tiles in
  // this row reveal their color staggered; keyboard colors hold until it ends.
  const [flippingRow, setFlippingRow] = useState(-1);
  // Bumps to force the shake animation on an invalid guess.
  const [shake, setShake] = useState(0);
  // Today's tile-grid leaderboard (loaded once the day is finished).
  const [lb, setLb] = useState<{ entries: WordleLbEntry[]; avatars: Record<string, string> } | null>(null);

  // Synchronous re-entry guard — `busy` state can't stop two events that land
  // before React re-renders. Mirrors games/trivia/Trivia.tsx.
  const inFlightRef = useRef(false);
  // Mirror of `current` for the window keydown handler (which closes over stale
  // state otherwise).
  const currentRef = useRef("");
  const doneRef = useRef(false);

  useEffect(() => { currentRef.current = current; }, [current]);
  useEffect(() => { doneRef.current = done; }, [done]);

  // Load everyone's tile grids once today's puzzle is finished for this user.
  useEffect(() => {
    if (!done) return;
    let alive = true;
    wordleLeaderboard()
      .then((r) => { if (alive && r.success) setLb({ entries: r.entries, avatars: r.avatars }); })
      .catch(() => {});
    return () => { alive = false; };
  }, [done]);

  // ── initial load: in-progress board or finished recap ──────────────────
  useEffect(() => {
    let alive = true;
    wordleState()
      .then((res) => {
        if (!alive) return;
        if (!res.success) {
          setStatus(`❌ ${res.reason ?? "Could not load the puzzle."}`);
          setLoaded(true);
          return;
        }
        setRows(res.rows ?? []);
        setDone(res.done);
        setWon(res.won);
        setAnswer(res.answer ?? null);
        if (res.done) {
          setReward(typeof res.reward === "number" ? res.reward : null);
          setAuditId(res.audit_id ?? null);
          setStatus(recapMessage(res.won, res.answer ?? null, res.reward ?? null));
        } else {
          setStatus("Guess the 5-letter word. 6 tries.");
        }
        setLoaded(true);
      })
      .catch((e) => {
        if (!alive) return;
        setStatus(String(e));
        setLoaded(true);
      });
    return () => { alive = false; };
  }, []);

  // ── physical keyboard input ─────────────────────────────────────────────
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (doneRef.current || inFlightRef.current || flippingRow >= 0) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Enter") { e.preventDefault(); void submit(); return; }
      if (e.key === "Backspace") {
        e.preventDefault();
        setCurrent((c) => c.slice(0, -1));
        return;
      }
      if (/^[a-zA-Z]$/.test(e.key)) {
        e.preventDefault();
        setCurrent((c) => (c.length < WORD_LEN ? c + e.key.toUpperCase() : c));
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // submit/flippingRow captured via refs + closure; re-bind on flip change.
  }, [flippingRow]); // eslint-disable-line react-hooks/exhaustive-deps

  function pressKey(k: string) {
    if (doneRef.current || inFlightRef.current || flippingRow >= 0) return;
    if (k === "ENTER") { void submit(); return; }
    if (k === "BACK") { setCurrent((c) => c.slice(0, -1)); return; }
    setCurrent((c) => (c.length < WORD_LEN ? c + k : c));
  }

  async function submit() {
    if (inFlightRef.current || doneRef.current) return;
    const guess = currentRef.current;
    if (guess.length !== WORD_LEN) {
      setStatus("Not enough letters.");
      setShake((s) => s + 1);
      return;
    }
    inFlightRef.current = true;
    setStatus("");
    try {
      const res = await wordleGuess(guess);
      if (!res.success) {
        // 400 invalid guess / 409 already played today — show the reason and
        // keep the typed row so they can fix it (unless the day is over).
        setStatus(`❌ ${res.reason ?? "Invalid guess."}`);
        setShake((s) => s + 1);
        if (res.rows && res.rows.length) {
          // 409 after a finished day server-side: sync to the real board.
          setRows(res.rows);
          if (res.done) finishFrom(res.won, res.answer ?? null, null, null);
        }
        return;
      }
      // The newest scored row is the last in res.rows. Reveal with flips.
      const newRows = res.rows ?? [];
      const revealIdx = newRows.length - 1;
      setRows(newRows);
      setCurrent("");

      const reduced = prefersReducedMotion();
      if (reduced) {
        if (res.done) finishFrom(res.won, res.answer ?? null, res.reward ?? null, res.audit_id ?? null);
        else setStatus(`${res.guesses_left} ${res.guesses_left === 1 ? "guess" : "guesses"} left.`);
        return;
      }

      setFlippingRow(revealIdx);
      const total = FLIP_STAGGER_MS * (WORD_LEN - 1) + FLIP_DURATION_MS;
      await new Promise((r) => setTimeout(r, total));
      setFlippingRow(-1);
      if (res.done) finishFrom(res.won, res.answer ?? null, res.reward ?? null, res.audit_id ?? null);
      else setStatus(`${res.guesses_left} ${res.guesses_left === 1 ? "guess" : "guesses"} left.`);
    } catch (e) {
      setStatus(String(e));
    } finally {
      inFlightRef.current = false;
    }
  }

  function finishFrom(w: boolean, ans: string | null, rew: number | null, aud: string | null) {
    setDone(true);
    setWon(w);
    setAnswer(ans);
    setReward(rew);
    setAuditId(aud);
    setStatus(recapMessage(w, ans, rew));
    celebrate(w ? true : false);
  }

  // ── render ──────────────────────────────────────────────────────────────
  const keyStates = deriveKeyStates(rows, flippingRow);
  const inputLocked = done || flippingRow >= 0;

  return (
    <div className="wdl">
      <header className="wdl-topbar">
        <button onClick={onBack}>← Back</button>
        <h1>📝 Wordle</h1>
        <span className="wdl-daily-note">Daily puzzle — shared with !wordle</span>
      </header>

      <div className="wdl-board" aria-label="Wordle board">
        {Array.from({ length: MAX_GUESSES }).map((_, r) => {
          const scored = rows[r];
          const isCurrentInput = !done && r === rows.length;
          const flipping = r === flippingRow;
          return (
            <div
              key={r}
              className={`wdl-row${flipping ? " flipping" : ""}${
                isCurrentInput && shake ? " shake" : ""
              }`}
            >
              {Array.from({ length: WORD_LEN }).map((__, c) => {
                let letter = "";
                let state: WordleTileState | "" = "";
                let filled = false;
                if (scored) {
                  letter = scored.word[c] ?? "";
                  state = scored.states[c] ?? "absent";
                  filled = true;
                } else if (isCurrentInput) {
                  letter = current[c] ?? "";
                  filled = !!letter;
                }
                const revealCls = flipping ? ` reveal ${state}` : state ? ` ${state}` : "";
                return (
                  <div
                    key={c}
                    className={`wdl-tile${filled ? " filled" : ""}${revealCls}`}
                    style={flipping ? { animationDelay: `${c * FLIP_STAGGER_MS}ms` } : undefined}
                  >
                    <span className="wdl-letter">{letter}</span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>

      {status && <p className="wdl-status">{status}</p>}

      {done ? (
        <div className="wdl-recap">
          {won && reward != null && <p className="wdl-reward">+{reward.toLocaleString()} Bucks</p>}
          {won && auditId && <p className="wdl-receipt">🧾 Transaction ID: {auditId}</p>}
          {!won && answer && <p className="wdl-answer">The word was <strong>{answer}</strong>.</p>}
          <p className="muted">Come back tomorrow for a new word.</p>

          {lb && lb.entries.length > 0 && (
            <div className="wdl-lb">
              <h3 className="wdl-lb-title">Today's tiles · {lb.entries.length} {lb.entries.length === 1 ? "player" : "players"}</h3>
              <ul className="wdl-lb-list">
                {lb.entries.map((e) => (
                  <li key={e.uid} className="wdl-lb-row">
                    <div className="wdl-lb-who">
                      <Avatar url={lb.avatars[String(e.uid)]} name={e.name} size={22} />
                      <span className="wdl-lb-name">{e.name}</span>
                      <span className="wdl-lb-score">{e.won ? `${e.guesses}/6` : "X/6"}</span>
                    </div>
                    <div className="wdl-lb-grid" aria-label={e.won ? `Solved in ${e.guesses}` : "Did not solve"}>
                      {e.grid.map((rw, ri) => (
                        <div key={ri} className="wdl-lb-grow">
                          {rw.map((st, ci) => <span key={ci} className="wdl-lb-cell">{STATE_EMOJI[st]}</span>)}
                        </div>
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <div className="wdl-keyboard" aria-hidden={!loaded}>
          {KEY_ROWS.map((kr, i) => (
            <div className="wdl-krow" key={i}>
              {kr.map((k) => {
                const wide = k === "ENTER" || k === "BACK";
                const st = k.length === 1 ? keyStates[k] : undefined;
                return (
                  <button
                    key={k}
                    className={`wdl-key${wide ? " wide" : ""}${st ? ` ${st}` : ""}`}
                    disabled={inputLocked}
                    onClick={() => pressKey(k)}
                  >
                    {k === "BACK" ? "⌫" : k === "ENTER" ? "Enter" : k}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function recapMessage(won: boolean, answer: string | null, reward: number | null): string {
  if (won) return `🎉 Solved it!${reward ? ` +${reward.toLocaleString()} Bucks` : ""}`;
  return answer ? `❌ Out of guesses — the word was ${answer}.` : "❌ Out of guesses.";
}

// Best-known color per letter across all committed rows. While a row is mid-flip
// we exclude it so the keyboard updates only after the reveal finishes.
function deriveKeyStates(rows: WordleRow[], flippingRow: number): Record<string, WordleTileState> {
  const out: Record<string, WordleTileState> = {};
  rows.forEach((row, idx) => {
    if (idx === flippingRow) return;
    row.word.split("").forEach((ch, i) => {
      const st = row.states[i] ?? "absent";
      const prev = out[ch];
      if (!prev || STATE_RANK[st] > STATE_RANK[prev]) out[ch] = st;
    });
  });
  return out;
}
