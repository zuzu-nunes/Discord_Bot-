import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { getAchievements, getProfile, type Achievement, type Profile as ProfileT } from "../api";
import { Avatar } from "../components/Avatar";
import "./profile.css";

const GAME_NAMES: Record<string, string> = {
  visualcoinflip: "Coin Flip", visualpoker: "Poker", visualxtremeholdem: "Xtreme",
  visualvideopoker: "Video Poker", visualblackjack: "Blackjack", visualslots: "Slots",
  visualhighlow: "High-Low", visualhorserace: "Horse Race", visualwar: "War",
  visualbaccarat: "Baccarat", visualroulette: "Roulette", visualkeno: "Keno",
  visualplinko: "Plinko", visualmines: "Mines",
};

function fmt(n: number): string {
  return n.toLocaleString();
}

export function Profile({ session, onBack }: { session: Session; onBack: () => void }) {
  const [p, setP] = useState<ProfileT | null>(null);
  const [achs, setAchs] = useState<Achievement[]>([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    getProfile(session.userId).then(setP).catch((e) => setErr(String(e)));
    getAchievements(session.userId).then((r) => setAchs(r.achievements)).catch(() => {});
  }, [session.userId]);

  if (err) return <div className="center">⚠️ {err}<button onClick={onBack}>← Back</button></div>;
  if (!p) return <div className="center">Loading…</div>;

  const xpPct = Math.min(100, Math.round((p.rpg.xp / Math.max(1, p.rpg.xp_to_next)) * 100));
  const records = Object.entries(p.game_stats)
    .filter(([k, v]) => GAME_NAMES[k] && ((v.wins || 0) + (v.losses || 0)) > 0)
    .sort((a, b) => (b[1].wins + b[1].losses) - (a[1].wins + a[1].losses));

  // Career rollup across all tracked games.
  const totalWins = records.reduce((s, [, v]) => s + (v.wins || 0), 0);
  const totalGames = records.reduce((s, [, v]) => s + (v.wins || 0) + (v.losses || 0), 0);
  const winRate = totalGames > 0 ? Math.round((totalWins / totalGames) * 100) : null;
  const achUnlocked = achs.filter((a) => a.unlocked).length;
  const achTotal = achs.length || p.achievements_unlocked;

  const ATTRS: { emoji: string; label: string; val: number }[] = [
    { emoji: "💪", label: "Strength", val: p.rpg.strength },
    { emoji: "🏃", label: "Agility", val: p.rpg.agility },
    { emoji: "🧠", label: "Intellect", val: p.rpg.intelligence },
    { emoji: "🍀", label: "Luck", val: p.rpg.luck },
    { emoji: "😵", label: "Degeneracy", val: p.rpg.degenerate },
  ];

  return (
    <div className="profile">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>Player Card</h1>
        <span />
      </header>

      {/* ── hero player card ── */}
      <section className="pcard">
        <div className="pcard-glow" aria-hidden="true" />
        <div className="pcard-avatar">
          <Avatar url={p.avatar} name={session.username} size={84} />
          <span className="pcard-level">Lv {p.rpg.level}</span>
        </div>
        <div className="pcard-id">
          <h2 className="pcard-name">{session.username}</h2>
          {p.title && <span className="pcard-title">🏷️ {p.title}</span>}
          {p.rank != null && (
            <span className="pcard-rank">
              🏆 Rank <b>#{p.rank}</b>{p.rank_total ? <span className="muted"> / {p.rank_total}</span> : null} by wealth
            </span>
          )}
          <div className="pcard-xp">
            <div className="pcard-xp-bar"><div className="pcard-xp-fill" style={{ width: `${xpPct}%` }} /></div>
            <span className="muted">{fmt(p.rpg.xp)} / {fmt(p.rpg.xp_to_next)} XP</span>
          </div>
        </div>
      </section>

      {/* ── headline stats ── */}
      <section className="pstats">
        <Stat icon="💰" label="Wallet" value={fmt(p.currency)} />
        <Stat icon="📈" label="Net worth" value={fmt(p.net_worth)} />
        <Stat icon="❤️" label="Social" value={fmt(p.social_score)} />
        <Stat icon="🎯" label="Win rate" value={winRate != null ? `${winRate}%` : "—"} />
        <Stat icon="🎲" label="Games" value={fmt(totalGames)} />
        <Stat icon="🏅" label="Achievements" value={`${achUnlocked}/${achTotal}`} />
        <Stat icon="🎙️" label="Voice min" value={fmt(p.voice_minutes)} />
        <Stat icon="🧾" label="Wagers" value={fmt(p.total_gambling_transactions)} />
      </section>

      {/* ── RPG attributes ── */}
      <h3 className="bank-h">⚔️ Attributes</h3>
      <div className="pattrs">
        {ATTRS.map((a) => (
          <div key={a.label} className="pattr">
            <span className="pattr-emoji">{a.emoji}</span>
            <span className="pattr-val">{a.val}</span>
            <span className="pattr-label">{a.label}</span>
          </div>
        ))}
      </div>

      {/* ── game records ── */}
      <h3 className="bank-h">🎲 Game records</h3>
      {records.length === 0 ? (
        <p className="muted">No activity games played yet — hit the arcade!</p>
      ) : (
        <ul className="records">
          {records.map(([k, v]) => {
            const g = (v.wins || 0) + (v.losses || 0);
            const wr = g > 0 ? Math.round((v.wins / g) * 100) : 0;
            return (
              <li key={k}>
                <span>{GAME_NAMES[k]}</span>
                <span className="rec-bar" aria-hidden="true"><span style={{ width: `${wr}%` }} /></span>
                <span className="muted">{v.wins}W / {v.losses}L</span>
              </li>
            );
          })}
        </ul>
      )}

      {/* ── achievements ── */}
      <h3 className="bank-h">🏅 Achievements <span className="muted">({achUnlocked}/{achTotal})</span></h3>
      <div className="ach-grid">
        {achs.map((a) => (
          <div key={a.id} className={`ach ${a.unlocked ? "got" : "locked"}`} title={a.description}>
            <span className="ach-emoji">{a.unlocked ? a.emoji : "🔒"}</span>
            <span className="ach-name">{a.name}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function Stat({ icon, label, value }: { icon: string; label: string; value: string }) {
  return (
    <div className="pstat">
      <span className="pstat-icon">{icon}</span>
      <span className="pstat-v">{value}</span>
      <span className="pstat-l">{label}</span>
    </div>
  );
}
