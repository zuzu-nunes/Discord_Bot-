import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { getPlayerLeaderboard, type LeaderRow } from "../api";
import { Avatar } from "../components/Avatar";

export function Leaderboard({ session, onBack }: { session: Session; onBack: () => void }) {
  const [sortBy, setSortBy] = useState<"currency" | "social_score">("currency");
  const [rows, setRows] = useState<LeaderRow[]>([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    getPlayerLeaderboard(sortBy).then((r) => setRows(r.leaderboard)).catch((e) => setErr(String(e)));
  }, [sortBy]);

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🏆 Leaderboard</h1>
        <div className="track-picker">
          <button className={sortBy === "currency" ? "active" : ""} onClick={() => setSortBy("currency")}>Wealth</button>
          <button className={sortBy === "social_score" ? "active" : ""} onClick={() => setSortBy("social_score")}>Social</button>
        </div>
      </header>
      {err && <p className="muted">⚠️ {err}</p>}
      <ol className="lboard">
        {rows.map((r, i) => (
          <li key={r.user_id} className={String(r.user_id) === session.userId ? "me" : ""}>
            <span className="lb-rank">{i + 1}</span>
            <Avatar url={r.avatar} name={r.name} size={30} />
            <span className="lb-name">{r.name}</span>
            <span className="lb-val">
              {sortBy === "currency" ? `${r.currency.toLocaleString()} Bucks` : `${r.social_score} social`}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
