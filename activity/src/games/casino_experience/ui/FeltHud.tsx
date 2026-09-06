import { memo } from "react";
import { CRAPS_SPOTS, MINES_COUNTS, PLINKO_RISKS, VP_VARIANTS } from "../inWorldConstants";
import type { useInWorldGames } from "../hooks/useInWorldGames";
import type { Station } from "../stations";
import type { CasinoScene } from "../scene";

type Games = ReturnType<typeof useInWorldGames>;

export interface FeltHudProps {
  /** The whole useInWorldGames result. Passed as one object rather than 37
   *  separate props — the HUD reads most of the hook, and spelling that out
   *  would be a prop list nobody maintains. */
  g: Games;
  active: Station | null;
  youRef: React.MutableRefObject<string>;
  sceneRef: React.MutableRefObject<CasinoScene | null>;
}

/** The at-the-felt HUD: the shared multiplayer blackjack table panel, and the
 *  single-player felt controls for every in-world game.
 *
 *  memo'd — it re-rendered on every 12 Hz floor snapshot while living in the
 *  main component body, even standing in an empty hall with no game open. */
export const FeltHud = memo(function FeltHud({ g, active, youRef, sceneRef }: FeltHudProps) {
  return (
    <>
        {g.inWorld && !active && g.inWorld.shared && (() => {
          const t = g.tables[g.inWorld.id];
          const me = t?.seats.find((s) => s.pid === youRef.current);
          const myTurn = !!t && t.state === "acting" && t.turn === youRef.current;
          const turnSeat = t?.seats.find((s) => s.pid === t.turn);
          const canBet = (!t || t.state === "betting") && (!me || me.bet === 0);
          const phase = !t ? "Taking a seat…"
            : t.state === "betting" ? (t.ends_in != null ? `Betting closes in ${Math.ceil(t.ends_in)}s` : "Place a bet to start the round")
            : t.state === "acting" ? (myTurn ? `Your turn — ${Math.ceil(t.ends_in ?? 0)}s` : `Waiting for ${turnSeat?.name ?? "…"} (${Math.ceil(t.ends_in ?? 0)}s)`)
            : t.state === "dealer" ? "Dealer draws…"
            : "Results";
          return (
            <div className="ce-table-hud">
              <div className="ce-table-title">{g.inWorld.emoji} {g.inWorld.label} · 👥 {t?.seats.length ?? 1}/5</div>
              <div className="ce-table-msg">{phase}</div>
              {g.tableMsg && <div className="ce-table-msg">{g.tableMsg}</div>}
              {t && (
                <div className="ce-shared-seats">
                  <div className="ce-shared-seat">
                    🎩 <b>Dealer</b>{t.dealer.length > 0 && <> · {t.dealer.map(g.fmtCard).join(" ")}{t.dealer_score != null && <> ({t.dealer_score})</>}</>}
                  </div>
                  {t.seats.map((s) => (
                    <div key={s.pid} className={`ce-shared-seat${t.turn === s.pid ? " turn" : ""}`}>
                      {t.turn === s.pid ? "▶ " : ""}<b>{s.pid === youRef.current ? "You" : s.name}</b>
                      {s.bet > 0 ? <> · {s.bet.toLocaleString()}</> : <> · no bet</>}
                      {s.cards.length > 0 && <> · {s.cards.map(g.fmtCard).join(" ")} ({s.score})</>}
                      {s.result && <> · {s.result.toUpperCase()} {(s.net ?? 0) >= 0 ? "+" : ""}{(s.net ?? 0).toLocaleString()}</>}
                    </div>
                  ))}
                </div>
              )}
              <div className="ce-table-row">
                {canBet && (
                  <>
                    <span className="ce-table-lbl">Bet</span>
                    <input
                      type="number" min={1} value={g.tableBet}
                      onChange={(e) => g.setTableBet(Math.max(1, Math.floor(+e.target.value || 0)))}
                    />
                    <button className="ce-table-deal" onClick={g.placeSharedBet}>Place Bet</button>
                  </>
                )}
                {myTurn && (
                  <>
                    <button className="ce-table-deal" onClick={() => g.sharedAct("hit")}>Hit</button>
                    <button className="ce-table-deal" onClick={() => g.sharedAct("stand")}>Stand</button>
                    {(me?.cards.length ?? 0) === 2 && <button className="ce-table-deal" onClick={() => g.sharedAct("double")}>Double</button>}
                  </>
                )}
                <button className="ce-table-leave" onClick={g.leaveTable}>Leave</button>
              </div>
              <div className="ce-table-keys">
                {myTurn
                  ? <><b>H</b> hit · <b>S</b> stand{(me?.cards.length ?? 0) === 2 && <> · <b>D</b> double</>} · <b>Q</b> leave</>
                  : canBet
                  ? <><b>E</b>/<b>Space</b> place bet · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>
                  : <><b>Q</b> leave</>}
              </div>
            </div>
          );
        })()}

        {/* In-world table game (3D cards / dice / coin / wheel) — play at the felt with a toast result. */}
        {g.inWorld && !active && !g.inWorld.shared && (
          <div className="ce-table-hud">
            <div className="ce-table-title">{g.inWorld.emoji} {g.inWorld.label}</div>
            {g.tableMsg && <div className="ce-table-msg">{g.tableMsg}</div>}
            <div className="ce-table-row">
              {/* Bet is hidden once the wager is committed (High-Low mid-round / Blackjack in-hand / Video Poker dealt / Mines live). */}
              {!((g.inWorld.screen === "highlow" && g.hlBase) || (g.inWorld.screen === "blackjack" && g.bj) || (g.inWorld.screen === "videopoker" && g.vp) || (g.inWorld.screen === "mines" && g.mn)) && (
                <>
                  <span className="ce-table-lbl">Bet</span>
                  <input
                    type="number" min={1} value={g.tableBet}
                    onChange={(e) => g.setTableBet(Math.max(1, Math.floor(+e.target.value || 0)))}
                  />
                </>
              )}
              {g.inWorld.screen === "roulette" ? (
                <>
                  <button className="ce-table-chip" style={{ background: "#c0392b", color: "#fff", borderColor: "transparent" }} onClick={() => g.placeRoulette("red")} disabled={g.rouletteSpinning}>Red</button>
                  <button className="ce-table-chip" style={{ background: "#15171e", color: "#fff", borderColor: "transparent" }} onClick={() => g.placeRoulette("black")} disabled={g.rouletteSpinning}>Black</button>
                  <button className="ce-table-chip" onClick={() => g.placeRoulette("even")} disabled={g.rouletteSpinning}>Even</button>
                  <button className="ce-table-chip" onClick={() => g.placeRoulette("odd")} disabled={g.rouletteSpinning}>Odd</button>
                  <button className="ce-table-chip" onClick={() => g.placeRoulette("low")} disabled={g.rouletteSpinning}>1-18</button>
                  <button className="ce-table-chip" onClick={() => g.placeRoulette("high")} disabled={g.rouletteSpinning}>19-36</button>
                  <button className="ce-table-chip" onClick={() => g.placeRoulette("dozen:1")} disabled={g.rouletteSpinning}>1st12</button>
                  <button className="ce-table-chip" onClick={() => g.placeRoulette("dozen:2")} disabled={g.rouletteSpinning}>2nd12</button>
                  <button className="ce-table-chip" onClick={() => g.placeRoulette("dozen:3")} disabled={g.rouletteSpinning}>3rd12</button>
                  <button className="ce-table-chip" style={{ background: "#1f6f3a", color: "#fff", borderColor: "transparent" }} onClick={() => g.placeRoulette("straight:0")} disabled={g.rouletteSpinning}>0</button>
                  <input type="number" min={0} max={36} placeholder="#" value={g.rouletteStraight} onChange={(e) => g.setRouletteStraight(e.target.value)} disabled={g.rouletteSpinning} style={{ width: 56 }} />
                  <button className="ce-table-deal" onClick={() => g.rouletteStraight !== "" && g.placeRoulette(`straight:${parseInt(g.rouletteStraight, 10)}`)} disabled={g.rouletteSpinning || g.rouletteStraight === ""}>Spin #</button>
                </>
              ) : g.inWorld.screen === "videopoker" ? (
                !g.vp ? (
                  <>
                    {VP_VARIANTS.map((v) => (
                      <button key={v.key} className={`ce-table-chip${g.vpVariant === v.key ? " active" : ""}`} onClick={() => g.setVpVariant(v.key)} disabled={g.dealing}>{v.label}</button>
                    ))}
                    <button className="ce-table-deal" onClick={() => g.dealTable()} disabled={g.dealing}>{g.dealing ? "…" : "Deal"}</button>
                  </>
                ) : g.vp.phase === "double_offer" ? (
                  <>
                    <button className="ce-table-deal" onClick={() => g.vpDoubleAct("start")} disabled={g.dealing}>Double 🎲</button>
                    <button className="ce-table-leave" onClick={() => g.vpDoubleAct("collect")} disabled={g.dealing}>Collect 💰</button>
                  </>
                ) : g.vp.phase === "double_pick" ? (
                  <>
                    {[1, 2, 3, 4].map((i) => (
                      <button key={i} className="ce-table-chip" onClick={() => g.vpDoubleAct("pick", i)} disabled={g.dealing}>{i}</button>
                    ))}
                    <button className="ce-table-leave" onClick={() => g.vpDoubleAct("collect")} disabled={g.dealing}>Collect 💰</button>
                  </>
                ) : !g.vp.drawn ? (
                  <>
                    {[0, 1, 2, 3, 4].map((i) => (
                      <button key={i} className={`ce-table-chip${g.vpHolds[i] ? " active" : ""}`} onClick={() => g.toggleVpHold(i)} disabled={g.dealing}>{g.vpHolds[i] ? `✓${i + 1}` : i + 1}</button>
                    ))}
                    <button className="ce-table-deal" onClick={() => g.vpDrawHand()} disabled={g.dealing}>Draw</button>
                  </>
                ) : null
              ) : g.inWorld.screen === "blackjack" ? (
                g.bj ? (
                  <>
                    <button className="ce-table-deal" onClick={() => g.bjAct("hit")} disabled={g.dealing}>Hit</button>
                    <button className="ce-table-deal" onClick={() => g.bjAct("stand")} disabled={g.dealing}>Stand</button>
                    {g.bj.can_double && <button className="ce-table-deal" onClick={() => g.bjAct("double")} disabled={g.dealing}>Double</button>}
                    {g.bj.can_split && <button className="ce-table-deal" onClick={() => g.bjAct("split")} disabled={g.dealing}>Split ✂</button>}
                    {g.bj.can_insure && <button className="ce-table-deal" onClick={() => g.bjAct("insure")} disabled={g.dealing}>Insure 🛡</button>}
                  </>
                ) : (
                  <button className="ce-table-deal" onClick={() => g.dealTable()} disabled={g.dealing}>{g.dealing ? "…" : "Deal"}</button>
                )
              ) : g.inWorld.screen === "highlow" ? (
                g.hlBase ? (
                  <>
                    <button className="ce-table-deal" onClick={() => g.guessHL("higher")} disabled={g.dealing}>Higher ▲</button>
                    <button className="ce-table-deal" onClick={() => g.guessHL("lower")} disabled={g.dealing}>Lower ▼</button>
                  </>
                ) : (
                  <button className="ce-table-deal" onClick={() => g.dealTable()} disabled={g.dealing}>{g.dealing ? "…" : "Deal"}</button>
                )
              ) : g.inWorld.screen === "baccarat" ? (
                <>
                  <button className="ce-table-deal" onClick={() => g.dealTable("player")} disabled={g.dealing}>Player</button>
                  <button className="ce-table-deal" onClick={() => g.dealTable("banker")} disabled={g.dealing}>Banker</button>
                  <button className="ce-table-deal" onClick={() => g.dealTable("tie")} disabled={g.dealing}>Tie</button>
                </>
              ) : g.inWorld.screen === "craps" ? (
                // Multi-bet layout: click to chip a spot up (again to stack),
                // shift-click to take it back down, then Roll settles the lot.
                <>
                  {CRAPS_SPOTS.map((s) => {
                    const staked = g.crapsBets[s.key] ?? 0;
                    return (
                      <button
                        key={s.key}
                        className={`ce-table-chip${staked ? " active" : ""}`}
                        title={staked ? "Shift-click to remove" : "Click to place a chip"}
                        onClick={(ev) => (ev.shiftKey ? g.clearCrapsSpot(s.key) : g.placeCrapsBet(s.key))}
                        disabled={g.dealing}
                      >
                        <span className="ce-craps-dot" style={{ background: `#${s.color.toString(16).padStart(6, "0")}` }} />
                        {s.label}{staked ? ` · ${staked.toLocaleString()}` : ""}
                      </button>
                    );
                  })}
                  <button className="ce-table-chip" onClick={() => g.clearCrapsBets()} disabled={g.dealing || !g.crapsTotal}>Clear</button>
                  <button className="ce-table-deal" onClick={() => g.rollCraps()} disabled={g.dealing || !g.crapsTotal}>
                    {g.dealing ? "…" : `Roll 🎲${g.crapsTotal ? ` · ${g.crapsTotal.toLocaleString()}` : ""}`}
                  </button>
                </>
              ) : g.inWorld.screen === "coinflip" ? (
                <>
                  <button className="ce-table-deal" onClick={() => g.flipCoinBet("heads")} disabled={g.dealing}>Heads</button>
                  <button className="ce-table-deal" onClick={() => g.flipCoinBet("tails")} disabled={g.dealing}>Tails</button>
                </>
              ) : g.inWorld.screen === "slots" ? (
                <button className="ce-table-deal" onClick={() => g.spinSlotsBet()} disabled={g.dealing}>{g.dealing ? "…" : "Spin 🎰"}</button>
              ) : g.inWorld.screen === "plinko" ? (
                <>
                  {PLINKO_RISKS.map((r) => (
                    <button key={r.key} className={`ce-table-chip${g.plinkoRisk === r.key ? " active" : ""}`} onClick={() => g.setPlinkoRisk(r.key)} disabled={g.dealing}>{r.label}</button>
                  ))}
                  <button className="ce-table-deal" onClick={() => g.dropPlinkoBet()} disabled={g.dealing}>{g.dealing ? "…" : "Drop 📍"}</button>
                </>
              ) : g.inWorld.screen === "mines" ? (
                g.mn ? (
                  <>
                    {([["◀", 0, -1], ["▲", -1, 0], ["▼", 1, 0], ["▶", 0, 1]] as const).map(([lbl, dr, dc]) => (
                      <button key={lbl} className="ce-table-chip" onClick={() => {
                        const r = Math.floor(g.mnCursor / 5) + dr, c = (g.mnCursor % 5) + dc;
                        const next = r * 5 + c;
                        if (r < 0 || c < 0 || c > 4 || next > 23) return;
                        g.setMnCursor(next);
                        sceneRef.current?.setMinesCursor(next);
                      }}>{lbl}</button>
                    ))}
                    <button className="ce-table-deal" onClick={() => g.mnReveal(g.mnCursor)} disabled={g.dealing || g.mn.revealed.includes(g.mnCursor)}>Reveal</button>
                    <button className="ce-table-deal" onClick={() => g.mnCashOut()} disabled={g.dealing || g.mn.revealed.length === 0}>💰 {g.mn.multiplier}×</button>
                  </>
                ) : (
                  <>
                    {MINES_COUNTS.map((n) => (
                      <button key={n} className={`ce-table-chip${g.mnCount === n ? " active" : ""}`} onClick={() => g.setMnCount(n)} disabled={g.dealing}>{n} 💣</button>
                    ))}
                    <button className="ce-table-deal" onClick={() => g.dealMines()} disabled={g.dealing}>{g.dealing ? "…" : "Deal"}</button>
                  </>
                )
              ) : (
                <button className="ce-table-deal" onClick={() => g.dealTable()} disabled={g.dealing}>{g.dealing ? "…" : "Deal"}</button>
              )}
              <button className="ce-table-leave" onClick={g.leaveTable}>Leave</button>
            </div>
            <div className="ce-table-keys">
              {g.inWorld.screen === "roulette"
                ? <><b>R</b> red · <b>B</b> black · <b>E</b> even · <b>O</b> odd · <b>L</b> 1-18 · <b>H</b> 19-36 · <b>1/2/3</b> dozens · <b>G</b> 0 · <b>↑↓</b> bet · <b>Q</b> leave</>
                : g.inWorld.screen === "videopoker"
                ? (!g.vp
                    ? <><b>E</b>/<b>Space</b> deal · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>V</b> variant · <b>Q</b> leave</>
                    : g.vp.phase === "double_offer"
                    ? <><b>D</b> double · <b>C</b> collect · <b>Q</b> leave</>
                    : g.vp.phase === "double_pick"
                    ? <><b>1–4</b> pick · <b>C</b> collect · <b>Q</b> leave</>
                    : <><b>1–5</b> hold · <b>E</b>/<b>Space</b> draw · <b>Q</b> leave</>)
                : g.inWorld.screen === "blackjack"
                ? (g.bj
                    ? <><b>H</b> hit · <b>S</b> stand{g.bj.can_double && <> · <b>D</b> double</>}{g.bj.can_split && <> · <b>P</b> split</>}{g.bj.can_insure && <> · <b>I</b> insure</>} · <b>Q</b> leave</>
                    : <><b>E</b>/<b>Space</b> deal · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>)
                : g.inWorld.screen === "highlow"
                ? (g.hlBase
                    ? <><b>↑</b>/<b>H</b> higher · <b>↓</b>/<b>L</b> lower · <b>Q</b> leave</>
                    : <><b>E</b>/<b>Space</b> deal · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>)
                : g.inWorld.screen === "baccarat"
                ? <><b>P</b>/<b>1</b> player · <b>B</b>/<b>2</b> banker · <b>T</b>/<b>3</b> tie · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>
                : g.inWorld.screen === "craps"
                ? <><b>U</b>/<b>O</b>/<b>S</b>/<b>F</b>/<b>A</b>/<b>Y</b>/<b>N</b>/<b>X</b> chip a spot · <b>Shift</b>+key removes · <b>E</b>/<b>Space</b> roll · <b>C</b> clear · <b>↑↓</b> chip size (<b>Shift</b> ×10) · <b>Q</b> leave</>
                : g.inWorld.screen === "coinflip"
                ? <><b>H</b> heads · <b>T</b> tails · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>
                : g.inWorld.screen === "slots"
                ? <><b>E</b>/<b>Space</b> spin · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>
                : g.inWorld.screen === "plinko"
                ? <><b>E</b>/<b>Space</b> drop · <b>R</b>/<b>1-3</b> risk · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>
                : g.inWorld.screen === "mines"
                ? (g.mn
                    ? <><b>Arrows</b>/<b>WASD</b> pick tile · <b>E</b> reveal · <b>C</b> cash out · <b>Q</b> leave (forfeits)</>
                    : <><b>E</b>/<b>Space</b> deal · <b>M</b> mines · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>)
                : <><b>E</b>/<b>Space</b> deal · <b>↑↓</b> bet (<b>Shift</b> ×10) · <b>Q</b> leave</>}
            </div>
          </div>
        )}
    </>
  );
});
