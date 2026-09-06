import { useEffect, useMemo, useRef, useState } from "react";
import type { PetBattleResult } from "../../api";
import { celebrate } from "../../effects";
import "./pets.css";

const TURN_MS = 900;

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" &&
    !!window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Derive starting (max) HP per side from the log. The payload only carries
 * post-turn HP, so the highest value seen ≈ the starting HP. Fall back to a
 * sane floor so the bars never divide by zero. */
function deriveMaxHp(res: PetBattleResult): { you: number; foe: number } {
  let you = 1, foe = 1;
  for (const t of res.log) {
    you = Math.max(you, t.a_hp);
    foe = Math.max(foe, t.b_hp);
  }
  return { you, foe };
}

function hpColor(frac: number): string {
  if (frac > 0.5) return "#57f287";
  if (frac > 0.2) return "#ffd23f";
  return "#ff5555";
}

interface SpriteFx {
  lunge: boolean;
  hit: boolean;
  dmg: number | null;
  mult: number;
}
const NO_FX: SpriteFx = { lunge: false, hit: false, dmg: null, mult: 1 };

type Phase = "playing" | "done";

export function PetBattle({ result, onAgain, onBack }: {
  result: PetBattleResult;
  onAgain: () => void;
  onBack: () => void;
}) {
  const reduced = useMemo(prefersReducedMotion, []);
  const maxHp = useMemo(() => deriveMaxHp(result), [result]);

  const [idx, setIdx] = useState(-1);           // index of the last-played turn
  const [phase, setPhase] = useState<Phase>("playing");
  const [text, setText] = useState(`${result.you.name} vs. ${result.npc.name}!`);
  const [youFx, setYouFx] = useState<SpriteFx>(NO_FX);
  const [foeFx, setFoeFx] = useState<SpriteFx>(NO_FX);
  const [hype, setHype] = useState(0);          // 0..100 crowd-hype meter (the twist)
  const [finalBlow, setFinalBlow] = useState(false);
  const [skipped, setSkipped] = useState(false);

  // HP shown right now (animates via CSS width transition).
  const [youHp, setYouHp] = useState(maxHp.you);
  const [foeHp, setFoeHp] = useState(maxHp.foe);

  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const celebrated = useRef(false);

  function clearTimers() {
    timers.current.forEach(clearTimeout);
    timers.current = [];
  }
  function later(fn: () => void, ms: number) {
    timers.current.push(setTimeout(fn, ms));
  }

  // Crowd-hype rises as the battle gets closer (smaller HP gap = more tension).
  function computeHype(yh: number, fh: number): number {
    const yf = yh / maxHp.you;
    const ff = fh / maxHp.foe;
    const closeness = 1 - Math.abs(yf - ff);   // 1 when even, 0 when blowout
    const danger = 1 - Math.min(yf, ff);       // 1 when someone's near death
    return Math.round(Math.min(100, (closeness * 0.55 + danger * 0.55) * 100));
  }

  function finish() {
    setPhase("done");
    const lvl = result.you.leveled_up ? " · 🎉 LEVEL UP!" : "";
    setText(
      result.won
        ? `🏆 ${result.you.name} won! +${result.reward.toLocaleString()} Bucks · +${result.pet_xp} pet XP${lvl}`
        : `💀 ${result.you.name} was defeated by ${result.npc.name}…`
    );
    if (!celebrated.current) {
      celebrated.current = true;
      celebrate(result.won);
    }
  }

  // Jump straight to the resolved end-state (skip button / reduced motion).
  function jumpToEnd() {
    clearTimers();
    setSkipped(true);
    const last = result.log.length ? result.log[result.log.length - 1] : null;
    setIdx(result.log.length - 1);
    setYouHp(Math.max(0, last?.a_hp ?? maxHp.you));
    setFoeHp(Math.max(0, last?.b_hp ?? maxHp.foe));
    setYouFx(NO_FX);
    setFoeFx(NO_FX);
    setHype(computeHype(last?.a_hp ?? 0, last?.b_hp ?? 0));
    finish();
  }

  // Play one turn at `i`, then schedule the next.
  function playTurn(i: number) {
    const log = result.log;
    if (i >= log.length) {
      later(finish, 350);
      return;
    }
    const t = log[i];
    const youAttacking = t.side === "a";
    setIdx(i);
    setText(`${t.attacker} used ${t.move}!`);

    // attacker lunges
    if (youAttacking) setYouFx({ ...NO_FX, lunge: true });
    else setFoeFx({ ...NO_FX, lunge: true });

    // mid-lunge: contact — HP drops, target shakes, damage pops.
    later(() => {
      const isLast = i === log.length - 1;
      if (isLast && !reduced) {
        setFinalBlow(true);
        later(() => setFinalBlow(false), 700);
      }
      setYouHp(t.a_hp);
      setFoeHp(t.b_hp);
      setHype(computeHype(t.a_hp, t.b_hp));
      if (youAttacking) {
        setYouFx(NO_FX);
        setFoeFx({ lunge: false, hit: true, dmg: t.dmg, mult: t.mult });
      } else {
        setFoeFx(NO_FX);
        setYouFx({ lunge: false, hit: true, dmg: t.dmg, mult: t.mult });
      }
    }, 280);

    // clear hit fx, advance
    later(() => {
      setYouFx(NO_FX);
      setFoeFx(NO_FX);
      playTurn(i + 1);
    }, TURN_MS);
  }

  useEffect(() => {
    if (reduced) {
      jumpToEnd();
      return clearTimers;
    }
    later(() => playTurn(0), 700);
    return clearTimers;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const youFrac = Math.max(0, youHp) / maxHp.you;
  const foeFrac = Math.max(0, foeHp) / maxHp.foe;

  // Which sprite shows the win/faint pose at the end.
  const youFaint = phase === "done" && !result.won;
  const foeFaint = phase === "done" && result.won;
  const youCheer = phase === "done" && result.won;
  const foeCheer = phase === "done" && !result.won;

  function spriteClass(side: "mine" | "foe", fx: SpriteFx, faint: boolean, cheer: boolean): string {
    const c = ["pb-sprite"];
    if (faint) c.push("faint");
    else if (cheer) c.push("cheer");
    else if (fx.lunge) c.push(side === "mine" ? "lunge-mine" : "lunge-foe");
    else if (fx.hit) c.push("hit");
    else if (phase === "playing") c.push("idle");
    return c.join(" ");
  }

  function dmgClass(mult: number): string {
    if (mult > 1) return "pb-dmg super";
    if (mult < 1) return "pb-dmg weak";
    return "pb-dmg";
  }

  return (
    <div className="pet-battle">
      <div className={`pb-arena${finalBlow ? " finalblow" : ""}`}>
        {finalBlow && <div className="pb-flash" />}

        {/* Crowd hype meter — the twist */}
        <div className={`pb-hype${hype >= 90 ? " maxed" : ""}`}>
          <div className="pb-hype-label">{hype >= 90 ? "🔥 CROWD GOES WILD 🔥" : "Crowd Hype"}</div>
          <div className="pb-hype-track">
            <div className="pb-hype-fill" style={{ width: `${hype}%` }} />
          </div>
        </div>

        {/* Foe — top-right */}
        <div className="pb-slot foe">
          <div className="pb-plate">
            <div className="pb-plate-top">
              <span>{result.npc.name}</span>
              <span className="pb-plate-lvl">Lv {result.npc.level}</span>
            </div>
            <div className="pb-hpbar">
              <div className="pb-hpfill" style={{ width: `${foeFrac * 100}%`, background: hpColor(foeFrac) }} />
            </div>
            <div className="pb-hp-num">{Math.max(0, Math.round(foeHp))} / {maxHp.foe}</div>
          </div>
          <div className="pb-platform" />
          <div className={spriteClass("foe", foeFx, foeFaint, foeCheer)}>
            {result.npc.emoji}
            {foeFx.dmg != null && <span key={`f${idx}`} className={dmgClass(foeFx.mult)}>-{foeFx.dmg}{foeFx.mult > 1 ? " ✦" : ""}</span>}
          </div>
        </div>

        {/* Mine — bottom-left */}
        <div className="pb-slot mine">
          <div className="pb-plate">
            <div className="pb-plate-top">
              <span>{result.you.name}</span>
              <span className="pb-plate-lvl">Lv {result.you.level}</span>
            </div>
            <div className="pb-hpbar">
              <div className="pb-hpfill" style={{ width: `${youFrac * 100}%`, background: hpColor(youFrac) }} />
            </div>
            <div className="pb-hp-num">{Math.max(0, Math.round(youHp))} / {maxHp.you}</div>
          </div>
          <div className="pb-platform" />
          <div className={spriteClass("mine", youFx, youFaint, youCheer)}>
            {result.you.emoji}
            {youFx.dmg != null && <span key={`y${idx}`} className={dmgClass(youFx.mult)}>-{youFx.dmg}{youFx.mult > 1 ? " ✦" : ""}</span>}
          </div>
        </div>

        {phase === "playing" && !skipped && (
          <button className="pb-skip" onClick={jumpToEnd}>Skip ⏭</button>
        )}
      </div>

      <div className="pb-textbox">
        <span>{text}{phase === "playing" && <span className="pb-caret">▾</span>}</span>
      </div>

      {phase === "done" && (
        <div className="pb-controls">
          <button onClick={onAgain}>⚔️ Battle again</button>
          <button onClick={onBack}>← Back to pets</button>
        </div>
      )}
    </div>
  );
}
