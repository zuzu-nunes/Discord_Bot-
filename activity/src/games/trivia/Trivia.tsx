import { useRef, useState } from "react";
import type { Session } from "../../discord";
import { triviaAnswer, triviaStart, type TriviaQuestion } from "../../api";
import { celebrate } from "../../effects";
import { TriviaTable } from "./TriviaTable";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";

export function Trivia({ session, onBack }: { session: Session; onBack: () => void }) {
  const [mode, setMode] = useState<"choose" | "solo" | "table">("choose");
  if (mode === "solo") return <TriviaSolo session={session} onBack={() => setMode("choose")} />;
  if (mode === "table") return <TriviaTable session={session} onBack={() => setMode("choose")} />;
  return (
    <div className="center">
      <h1>❓ Trivia</h1>
      <p className="muted">Play solo for Bucks, or join the Everyone Trivia table (2+ players).</p>
      <div className="cf-actions">
        <button onClick={() => setMode("solo")}>Solo</button>
        <button onClick={() => setMode("table")}>Everyone Trivia</button>
      </div>
      <button onClick={onBack}>← Back</button>
    </div>
  );
}

function TriviaSolo({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [q, setQ] = useState<TriviaQuestion | null>(null);
  const [answered, setAnswered] = useState<{ correct: boolean; correct_answer: string; reward: number } | null>(null);
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [msg, setMsg] = useState("Test your knowledge for Bucks + RPG XP.");
  const [busy, setBusy] = useState(false);
  // Synchronous re-entry guard — the `busy` state can't stop two clicks that
  // land before React re-renders, which used to double-submit and surface the
  // server's "no active question" 400 as a bogus wrong answer ("undefined").
  const inFlightRef = useRef(false);

  async function start() {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy(true);
    setAnswered(null);
    setBuff(null);
    setMsg("");
    try {
      const res = await triviaStart();
      if (!res.success) {
        // Clear any stale question — re-showing it left an unanswerable
        // duplicate on screen (the server no longer has it).
        setQ(null);
        setMsg(`❌ ${res.reason ?? "Could not fetch a question. Try again."}`);
      } else {
        setQ(res);
      }
    } catch (e) {
      setQ(null);
      setMsg(String(e));
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  }

  async function answer(option: string) {
    if (inFlightRef.current || busy || answered) return;
    inFlightRef.current = true;
    setBusy(true);
    try {
      const res = await triviaAnswer(option);
      if (!res.success || typeof res.correct_answer !== "string") {
        // The round is gone server-side (double-submit / restart race) —
        // don't pretend it was answered wrong, just reset cleanly.
        setQ(null);
        setMsg(`❌ ${res.reason ?? "That round expired — start a new question."}`);
        return;
      }
      setAnswered({ correct: res.correct, correct_answer: res.correct_answer, reward: res.reward });
      setBuff(res.buff ?? null);
      setMsg(res.correct ? `✅ Correct! +${res.reward} Bucks` : `❌ Wrong — it was “${res.correct_answer}”.`);
      celebrate(res.correct ? true : false);
    } catch (e) {
      setMsg(String(e));
    } finally {
      inFlightRef.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="quests">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>❓ Trivia</h1>
      </header>

      {q ? (
        <>
          <p className="muted">{q.category} · {q.difficulty} · {q.reward} Bucks</p>
          <p className="quest-text">{q.question}</p>
          <div className="quest-choices">
            {q.options.map((o) => {
              const cls = answered
                ? o === answered.correct_answer
                  ? "quest-choice correct-ans"
                  : "quest-choice"
                : "quest-choice";
              return (
                <button key={o} className={cls} disabled={busy || !!answered} onClick={() => answer(o)}>{o}</button>
              );
            })}
          </div>
        </>
      ) : (
        <p className="cf-msg">{msg}</p>
      )}

      {(answered || !q) && (
        <>
          {answered && <p className="cf-msg">{msg}</p>}
          {answered && <BuffBanner buff={buff} />}
          <div className="cf-actions"><button disabled={busy} onClick={start}>{q ? "Next question" : "Start"}</button></div>
        </>
      )}
    </div>
  );
}
