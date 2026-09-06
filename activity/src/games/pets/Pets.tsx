import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { getBestiary, getMyPets, petBattle, type PetBattleResult, type PetItem, type Species } from "../../api";
import { PetBattle } from "./PetBattle";

type Tab = "mine" | "battle" | "bestiary";

export function Pets({ session, onBack }: { session: Session; onBack: () => void }) {
  const [tab, setTab] = useState<Tab>("mine");
  const [pets, setPets] = useState<PetItem[]>([]);
  const [species, setSpecies] = useState<Species[]>([]);
  const [result, setResult] = useState<PetBattleResult | null>(null);
  const [battleNonce, setBattleNonce] = useState(0);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  function loadPets() {
    getMyPets(session.userId).then((r) => setPets(r.pets)).catch(() => setPets([]));
  }
  useEffect(loadPets, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (tab === "bestiary" && species.length === 0) getBestiary().then((r) => setSpecies(r.species)).catch(() => {});
  }, [tab, species.length]);

  async function battle() {
    setBusy(true);
    setResult(null);
    setMsg("⚔️ Finding an opponent…");
    try {
      const res = await petBattle();
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      setMsg("");
      setBattleNonce((n) => n + 1);
      setResult(res);
      loadPets();
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🐾 Pets</h1>
        <div className="track-picker">
          <button className={tab === "mine" ? "active" : ""} onClick={() => setTab("mine")}>Mine</button>
          <button className={tab === "battle" ? "active" : ""} onClick={() => setTab("battle")}>Battle</button>
          <button className={tab === "bestiary" ? "active" : ""} onClick={() => setTab("bestiary")}>Bestiary</button>
        </div>
      </header>

      {tab === "mine" && (
        pets.length === 0 ? (
          <p className="muted">No pets yet — adopt one with the bot (`!adopt`).</p>
        ) : (
          <ul className="petlist">
            {pets.map((p) => (
              <li key={p.pet_id}>
                <span className="pet-emoji">{p.emoji}{p.is_shiny ? "✨" : ""}</span>
                <span className="pet-main">
                  <b>{p.name}{p.is_active ? " ⭐" : ""}</b>
                  <span className="muted"> Lv {p.level} · {p.type}</span>
                  <span className="muted"> · {p.wins}W/{p.losses}L</span>
                </span>
                <span className="muted pet-stats">❤️{p.stats.hp} ⚔️{p.stats.attack} 🛡️{p.stats.defense} 💨{p.stats.speed}</span>
              </li>
            ))}
          </ul>
        )
      )}

      {tab === "battle" && (
        result ? (
          <PetBattle
            key={battleNonce}
            result={result}
            onAgain={battle}
            onBack={() => setResult(null)}
          />
        ) : (
          <div className="pet-battle">
            <p className="muted">Send your active pet to spar a wild pet for Bucks + XP.</p>
            <div className="cf-actions"><button disabled={busy} onClick={battle}>Battle a wild pet</button></div>
            {msg && <p className="cf-msg">{msg}</p>}
          </div>
        )
      )}

      {tab === "bestiary" && (
        <div className="ach-grid">
          {species.map((s) => (
            <div key={s.id} className="ach got" title={s.description}>
              <span className="ach-emoji">{s.emoji}</span>
              <span className="ach-name">{s.name}</span>
              <span className="muted" style={{ fontSize: 10 }}>{s.type} · {s.rarity}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
