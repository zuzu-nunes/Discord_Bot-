import { useMemo, useState } from "react";
import type { Session } from "../../discord";
import { questChoose, questStart, type QuestNode } from "../../api";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import "./quests.css";

// Biomes give each quest a distinct mood without needing to parse the
// (procedurally/LLM-generated) title — we hash the title to a fixed biome so a
// given quest always looks the same, but different quests feel different.
const BIOMES = [
  { key: "dungeon", motif: "🔥", name: "Torchlit Dungeon" },
  { key: "forest", motif: "🍃", name: "Whispering Forest" },
  { key: "cavern", motif: "💧", name: "Echoing Cavern" },
  { key: "ruins", motif: "⛩️", name: "Sunken Ruins" },
  { key: "abyss", motif: "🌑", name: "The Abyss" },
];
function biomeFor(seed: string) {
  let h = 0;
  for (let i = 0; i < seed.length; i++) h = (h * 31 + seed.charCodeAt(i)) >>> 0;
  return BIOMES[h % BIOMES.length];
}

const STAT_ICON: Record<string, string> = {
  strength: "💪", agility: "🏃", intelligence: "🧠",
  luck: "🍀", degenerate: "😈", charisma: "✨", endurance: "🛡️",
};

// A handful of drifting motes — kept tiny + transform/opacity-only so the
// backdrop never costs frames (lesson from the theme-fx work).
const MOTES = Array.from({ length: 14 }, (_, i) => i);

export function Quests({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [node, setNode] = useState<QuestNode | null>(null);
  const [msg, setMsg] = useState("Embark on a procedurally-generated adventure for Bucks + RPG XP.");
  const [busy, setBusy] = useState(false);

  const biome = useMemo(() => biomeFor(node?.title || node?.node || "tavern"), [node?.title, node?.node]);
  const result = node?.result;
  // Scene mood: result outcome tints the whole stage; otherwise the biome.
  const mood = result ? (result.is_evil ? "evil" : result.outcome === "win" ? "victory" : "defeat") : biome.key;

  async function start() {
    setBusy(true);
    setMsg("");
    playSound("flip");
    try {
      const res = await questStart();
      if (!res.success) {
        if (res.on_cooldown) {
          const s = Math.round(res.remaining_seconds ?? 0);
          setMsg(`🛡️ Resting — new quest in ${Math.floor(s / 60)}m ${s % 60}s`);
        } else {
          setMsg(`❌ ${res.reason ?? "failed"}`);
        }
        setNode(null);
        return;
      }
      setNode(res);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function choose(nextNode: string) {
    setBusy(true);
    playSound("click");
    try {
      const res = await questChoose(nextNode);
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      setNode(res);
      if (res.result) {
        if (res.result.outcome === "win") playSound("bigwin");
        celebrate(res.result.outcome === "win" ? true : false);
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  const stats = node?.stats;

  return (
    <div className={`quest-scene mood-${mood}`}>
      <div className="quest-bg" aria-hidden="true">
        <div className="quest-bg-glow" />
        <div className="quest-bg-vignette" />
        <div className="quest-motes">
          {MOTES.map((i) => (
            <span key={i} className="mote" style={{
              left: `${(i * 37) % 100}%`,
              animationDelay: `${(i % 7) * 0.9}s`,
              animationDuration: `${7 + (i % 5) * 2}s`,
            }} />
          ))}
        </div>
        <div className="quest-motif">{biome.motif}</div>
      </div>

      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🗡️ Quest</h1>
      </header>

      {stats && (
        <div className="quest-stats" aria-label="Your stats">
          {Object.entries(stats).map(([k, v]) => (
            <span key={k} className="quest-statchip" title={k}>
              <i>{STAT_ICON[k] ?? "▫️"}</i>{v}
            </span>
          ))}
        </div>
      )}

      <div className="quest-stage">
        {node?.title && (
          <h2 className="quest-banner">
            <span className="quest-banner-biome">{biome.name}</span>
            {node.title}
          </h2>
        )}

        <div className="quest-scroll">
          {node?.text ? (
            <p className="quest-text">{node.text}</p>
          ) : (
            <p className="quest-idle">{msg}</p>
          )}

          {node && !result && node.choices && (
            <div className="quest-choices">
              {node.choices.map((c) => (
                <button
                  key={c.next_node + c.label}
                  className={`quest-choice${c.locked ? " locked" : ""}`}
                  disabled={busy || c.locked}
                  onClick={() => choose(c.next_node)}
                >
                  <span className="quest-rune">{c.locked ? "🔒" : "❯"}</span>
                  <span className="quest-choice-label">{c.label}</span>
                  {c.req && (
                    <span className={`quest-req ${c.locked ? "locked" : ""}`}>
                      {STAT_ICON[c.req.stat] ?? ""}{c.req.stat} {c.req.val}
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}

          {result && (
            <div className={`quest-result ${result.outcome === "win" ? "win" : "fail"}`}>
              <p className="quest-verdict">
                {result.outcome === "win" ? "🏆 Quest Complete!" : "💀 Quest Failed"}
                {result.is_evil ? " 😈" : ""}
              </p>
              <div className="quest-rewards">
                <span className={`quest-reward ${result.bucks_delta >= 0 ? "good" : "bad"}`}>
                  {result.bucks_delta >= 0 ? "⭐" : "💸"} {result.bucks_delta >= 0 ? "+" : ""}{result.bucks_delta.toLocaleString()} Bucks
                </span>
                <span className="quest-reward">🔮 +{result.rpg_xp} XP</span>
                {result.item && <span className="quest-reward loot">📦 {result.item}</span>}
              </div>
              {result.leveled_up && <p className="quest-level">🎉 Level up! Now level {result.new_level}</p>}
            </div>
          )}
        </div>
      </div>

      {(!node || result) && (
        <div className="quest-cta">
          <button disabled={busy} onClick={start}>{node ? "⚔️ New quest" : "⚔️ Begin quest"}</button>
        </div>
      )}
    </div>
  );
}
