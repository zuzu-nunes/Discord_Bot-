import { useEffect, useRef, useState } from "react";
import { playSound } from "../../../sounds";
import {
  warPlay, baccaratPlay, hlDeal, hlGuess, bjDeal, bjAction, vpDeal, vpDraw, vpDouble,
  roulettePlay, crapsRoll, coinflip, slotsSpin, plinkoPlay, minesDeal, minesReveal,
  minesCashout, forfeitGame, requestWalletRefresh,
} from "../../../api";
import type { CasinoScene } from "../scene";
import type { Station } from "../stations";
import type { TableView, TableCardView } from "../types";
import { CRAPS_SPOTS } from "../inWorldConstants";

/** Every in-world (at-the-felt) gambling game in one hook: blackjack, video
 *  poker, mines, plinko, craps, roulette, slots, coin flip, high-low, war,
 *  baccarat, and the shared multiplayer blackjack tables.
 *
 *  This was ~540 lines wedged into the middle of CasinoExperience, interleaved
 *  with substance, strip-club and karting logic that has nothing to do with it.
 *  It comes out cleanly because the coupling is genuinely small: the whole
 *  cluster reads only seven things from the component, listed below.
 *
 *  The return surface is wide (48 values) because the felt HUD really does read
 *  all of it — that's the JSX's shape, not an artefact of the extraction. */
// Live in-world Blackjack hand (subset of the server /games/blackjack state we need
// to render the felt + decide which action keys/buttons to offer).
export interface BjView {
  resolved: boolean;
  player: { rank: string; suit: string }[];
  player_score: number;
  dealer: { rank: string; suit: string }[];
  dealer_score: number | null;
  can_double?: boolean;
  can_split?: boolean;
  can_insure?: boolean;
  split?: boolean;
  hands?: { cards: { rank: string; suit: string }[]; score: number }[];
  active_hand?: number;
  result?: { outcome: string; net: number };
  new_balance?: number;
}

// Live in-world Video Poker hand. Phases: deal → hold → draw → (optional
// double-or-nothing: offer → pick). Mirrors /games/videopoker state we render.
export type VpCard = { rank: string; suit: string };

export interface VpView {
  drawn: boolean;
  variant?: string;
  hand: VpCard[];
  phase?: string; // "" | "double_offer" | "double_pick" | "done"
  payout?: number;
  result?: { rank_display: string; multiplier: number; payout: number; net: number };
  double?: { dealer: VpCard; picks: number };
  double_result?: { outcome: string; dealer: VpCard; player: VpCard; picked_index: number };
  new_balance?: number;
}

// Live in-world Mines round (the /games/mines state we render on the felt board).
export interface MnView {
  bet: number;
  grid: number;
  mine_count: number;
  revealed: number[];
  busted: boolean;
  cashed: boolean;
  resolved: boolean;
  multiplier: number;
  next_multiplier: number;
  mines?: number[]; // only present once resolved
  result?: { outcome: string; net: number; multiplier: number; payout: number };
}

// Station screen → the /api/games/forfeit game name that settles its held hand.
// These are the single-player games where the server keeps ONE open hand per
// user and rejects a new deal until it resolves, so leaving the felt has to
// close it (see leaveTable). Keep in sync with _FORFEITABLE_GAMES in
// cogs/activity_api.py.
const HELD_HAND_GAMES: Record<string, string> = {
  blackjack: "blackjack",
  highlow: "highlow",
  videopoker: "videopoker",
  mines: "mines",
};

// Card shapes for the felt renderers (dz/dx are offsets from the table centre).
type Card = { rank: string; suit: string };
type TableCard = { card: Card | null; dz: number; dx?: number; label?: string; scale?: number };

export interface InWorldGamesDeps {
  sceneRef: React.MutableRefObject<CasinoScene | null>;
  /** Our own player id, for finding our seat/turn at a shared table. */
  youRef: React.MutableRefObject<string>;
  /** Unmount-safe setTimeout (see useManagedTimeout). */
  later: (fn: () => void, ms: number) => number;
  /** Send a message on the floor socket (shared-table bets/actions). */
  sendFloorMsg: (msg: Record<string, unknown>) => void;
}

export function useInWorldGames({ sceneRef, youRef, later, sendFloorMsg }: InWorldGamesDeps) {
  const [inWorld, setInWorld] = useState<Station | null>(null);
  // Shared multiplayer blackjack tables (station.shared): the latest per-table
  // views from the floor snapshot, plus our own pid to find our seat/turn.
  const [tables, setTables] = useState<Record<string, TableView>>({});
  // Shared state for the immersive in-world table games (War, Baccarat, …).
  const [tableBet, setTableBet] = useState(100);
  const [tableMsg, setTableMsg] = useState("");
  // High-Low is a two-phase round: once a base card is dealt, `hlBase` holds it and
  // the HUD/keys switch from Deal+bet to Higher/Lower until the guess resolves.
  const [hlBase, setHlBase] = useState<{ rank: string; suit: string } | null>(null);
  // Blackjack holds the live hand while it's in progress (null = pre-deal / resolved);
  // its flags drive which action keys/buttons are offered (hit/stand/double/split/insure).
  const [bj, setBj] = useState<BjView | null>(null);
  // Video Poker: the live hand, the per-card hold selections, and the chosen variant.
  const [vp, setVp] = useState<VpView | null>(null);
  const [vpHolds, setVpHolds] = useState<boolean[]>([false, false, false, false, false]);
  const [vpVariant, setVpVariant] = useState<string>(() => localStorage.getItem("vp-variant") || "jacks");
  // Plinko: the chosen risk level (payout table) — persisted like the VP variant.
  const [plinkoRisk, setPlinkoRisk] = useState<string>(() => localStorage.getItem("plinko-risk") || "medium");
  // Mines: the live round, the keyboard cursor tile, and the mine-count choice.
  const [mn, setMn] = useState<MnView | null>(null);
  const [mnCursor, setMnCursor] = useState(12);
  const [mnCount, setMnCount] = useState<number>(() => parseInt(localStorage.getItem("mines-count") || "5", 10) || 5);
  // Craps: the layout you've chipped up so far, {spot key: staked amount}. Empty
  // between rolls — the in-world table settles and clears the whole layout.
  const [crapsBets, setCrapsBets] = useState<Record<string, number>>({});
  // Roulette: true while the ~4s wheel animation is playing (locks the bet buttons).
  const [rouletteSpinning, setRouletteSpinning] = useState(false);
  const [rouletteStraight, setRouletteStraight] = useState("");
  const [dealing, setDealing] = useState(false);

  // Seat token, bumped every time we sit down at or leave a table. Async
  // handlers snapshot it before their await and bail if it moved.
  //
  // Without this, a response (or a settle timer) that lands after you've walked
  // away still runs its closure's `inWorld` — the station you WERE at — so it
  // deals cards onto an abandoned felt, where they hang in mid-air until the
  // next game clears them, and fires a result toast over whatever you sat at
  // next. The `if (!inWorld) return` guards can't catch it: those read the
  // closure's value, which is still the old station, not the live null.
  const tableSeqRef = useRef(0);
  useEffect(() => { tableSeqRef.current++; }, [inWorld]);
  const stillSeated = (tok: number) => tableSeqRef.current === tok;

  function renderBj(res: BjView, floor: number, x: number, z: number) {
    const cards: TableCard[] = [];
    const shown = (c: Card): Card | null => (c && c.rank === "?" ? null : c);
    const split = !!(res.split && res.hands && res.hands.length > 1);
    const layAt = (hand: Card[], dz: number, cx: number, label: string) => {
      const n = hand.length;
      // Cards are 0.62 wide — space at 0.68 so they never overlap; long hands
      // (and side-by-side split hands) shrink to keep the row on the felt.
      const scale = split || n >= 5 ? 0.8 : 1;
      const gap = 0.68 * scale;
      hand.forEach((c, i) => cards.push({ card: shown(c), dz, dx: cx + (i - (n - 1) / 2) * gap, label: i === 0 ? label : undefined, scale }));
    };
    layAt(res.dealer ?? [], -0.6, 0, `Dealer (${res.dealer_score ?? "?"})`);
    if (res.split && res.hands && res.hands.length > 1) {
      res.hands.forEach((h, hi) => {
        const active = !res.resolved && (res.active_hand ?? 0) === hi;
        layAt(h.cards, 0.6, hi === 0 ? -1.3 : 1.3, `H${hi + 1} (${h.score})${active ? " ▶" : ""}`);
      });
    } else {
      layAt(res.player ?? [], 0.6, 0, `You (${res.player_score})`);
    }
    sceneRef.current?.dealCards(x, z, floor, cards);
  }

  // Apply a Blackjack deal/action response: render the felt, then either keep the
  // hand live (setBj) or resolve it (toast + clear).
  function applyBj(res: BjView & { success?: boolean }) {
    if (!inWorld) return;
    renderBj(res, inWorld.floor ?? 0, inWorld.x, inWorld.z);
    if (res.resolved) {
      const n = res.result?.net ?? 0;
      playSound(n > 0 ? "win" : n < 0 ? "lose" : "flip");
      setTableMsg(`${(res.result?.outcome ?? "").toUpperCase()} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
      setBj(null);
    } else {
      setBj(res);
      setTableMsg(res.split ? `Hand ${(res.active_hand ?? 0) + 1}/2 — Hit or Stand` : "Hit, Stand, or Double.");
    }
  }

  // Blackjack hit/stand/double/split/insure.
  async function bjAct(action: string) {
    if (dealing || !inWorld) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      const res = await bjAction(action) as unknown as BjView & { success: boolean; reason?: string };
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason && !/^HTTP \d+$/.test(res.reason) ? res.reason : "That move isn't available."); return; }
      playSound("flip");
      applyBj(res);
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  // ── Shared multiplayer blackjack (station.shared) ─────────────────────────
  // The whole game is driven by the server's TableView (rides every snapshot);
  // the client only sends intents (table_bet / table_act) and renders the view.
  function placeSharedBet() {
    sendFloorMsg({ type: "table_bet", amount: Math.max(1, Math.floor(tableBet)) });
  }
  function sharedAct(action: "hit" | "stand" | "double") {
    playSound("click");
    sendFloorMsg({ type: "table_act", action });
  }
  const fmtCard = (c: TableCardView) => (c.rank === "?" ? "🂠" : `${c.rank}${c.suit}`);

  // Render the shared hand on the felt with the same dealCards API the solo
  // blackjack uses: dealer far side, YOUR hand near side, other seats' hands
  // small along the near rail. Re-laid only when the material state changes
  // (cards / phase / results) — never per 12 Hz snapshot (dealCards rebuilds
  // card textures each call).
  const sharedSigRef = useRef("");
  useEffect(() => {
    if (!inWorld?.shared) { sharedSigRef.current = ""; return; }
    const t = tables[inWorld.id];
    if (!t) return;
    const sig = JSON.stringify([t.state, t.dealer, t.seats.map((s) => [s.pid, s.cards, s.result])]);
    if (sig === sharedSigRef.current) return;
    sharedSigRef.current = sig;
    const cards: TableCard[] = [];
    const shown = (c: TableCardView): Card | null => (c && c.rank === "?" ? null : c);
    const lay = (hand: TableCardView[], dz: number, cx: number, label: string, scale = 1) => {
      const n = hand.length;
      hand.forEach((c, i) => cards.push({
        card: shown(c), dz, dx: cx + (i - (n - 1) / 2) * 0.5 * scale,
        label: i === 0 ? label : undefined, scale,
      }));
    };
    if (t.dealer.length) lay(t.dealer, -0.6, 0, `Dealer (${t.dealer_score ?? "?"})`);
    const me = t.seats.find((s) => s.pid === youRef.current);
    if (me && me.cards.length) lay(me.cards, 0.6, 0, `You (${me.score})`);
    const others = t.seats.filter((s) => s.pid !== youRef.current && s.cards.length > 0);
    others.forEach((s, i) => lay(s.cards, 1.05, (i - (others.length - 1) / 2) * 1.5, `${s.name} (${s.score})`, 0.45));
    sceneRef.current?.dealCards(inWorld.x, inWorld.z, inWorld.floor ?? 0, cards);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tables, inWorld]);

  // Phase-transition cues: a flip on the deal, the win/lose sting + your result
  // toast at payout (the server's per-seat net already includes buffs).
  const sharedPhaseRef = useRef("");
  useEffect(() => {
    if (!inWorld?.shared) { sharedPhaseRef.current = ""; return; }
    const t = tables[inWorld.id];
    if (!t || t.state === sharedPhaseRef.current) return;
    const first = sharedPhaseRef.current === "";
    sharedPhaseRef.current = t.state;
    if (first) return; // joined mid-round — don't replay cues for a round we watched start
    if (t.state === "acting") { playSound("flip"); setTableMsg(""); }
    else if (t.state === "payout") {
      const me = t.seats.find((s) => s.pid === youRef.current);
      if (me?.result) {
        const n = me.net ?? 0;
        playSound(n > 0 ? "win" : n < 0 ? "lose" : "flip");
        setTableMsg(`${me.result.toUpperCase()} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
        requestWalletRefresh();
      }
    } else if (t.state === "betting") setTableMsg("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tables, inWorld]);

  // Lay a Video Poker state on the felt: the 5-card hand (HOLD-tagged pre-draw), or
  // the double-or-nothing spread (dealer + 4 face-down picks), or the pick reveal.
  // Cards are shrunk (scale) so the 5-wide row fits the 2.2-unit felt — the table
  // camera zooms in to compensate (see enter()).
  const VP_CARD_SCALE = 0.62;
  function renderVp(state: VpView, holds: boolean[]) {
    if (!inWorld) return;
    const cards: TableCard[] = [];
    if (state.phase === "double_pick" && state.double) {
      cards.push({ card: state.double.dealer, dz: 0.3, dx: -1.05, label: "Dealer", scale: VP_CARD_SCALE });
      for (let j = 0; j < 4; j++) cards.push({ card: null, dz: 0.3, dx: -0.2 + j * 0.42, label: String(j + 1), scale: VP_CARD_SCALE });
    } else if (state.double_result) {
      cards.push({ card: state.double_result.dealer, dz: 0.3, dx: -0.45, label: "Dealer", scale: VP_CARD_SCALE });
      cards.push({ card: state.double_result.player, dz: 0.3, dx: 0.45, label: "You", scale: VP_CARD_SCALE });
    } else {
      (state.hand ?? []).forEach((c, i) => cards.push({
        card: c, dz: 0.3, dx: (i - 2) * 0.43, scale: VP_CARD_SCALE,
        label: (!state.drawn && holds[i]) ? "HOLD" : undefined,
      }));
    }
    sceneRef.current?.dealCards(inWorld.x, inWorld.z, inWorld.floor ?? 0, cards);
  }

  function toggleVpHold(i: number) {
    if (!vp || vp.drawn || dealing) return;
    playSound("click");
    setVpHolds((h) => {
      const next = h.map((v, j) => (j === i ? !v : v));
      if (vp) renderVp(vp, next);
      return next;
    });
  }

  async function vpDrawHand() {
    if (dealing || !vp) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      const res = await vpDraw(vpHolds) as unknown as VpView & { success: boolean; reason?: string };
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason || "Couldn't draw."); return; }
      renderVp(res, vpHolds);
      const r = res.result;
      const n = r?.net ?? 0;
      playSound(n > 0 ? "win" : n < 0 ? "lose" : "flip");
      if (res.phase === "double_offer") {
        setVp(res);
        setTableMsg(`${r?.rank_display ?? ""} — won ${(r?.payout ?? 0).toLocaleString()}! Double or collect?`);
      } else {
        setTableMsg(`${r?.rank_display ?? ""} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
        setVp(null);
      }
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  async function vpDoubleAct(action: string, index?: number) {
    if (dealing || !vp) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      const res = await vpDouble(action, index) as unknown as VpView & { success: boolean; reason?: string };
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason || "Couldn't do that."); return; }
      renderVp(res, vpHolds);
      if (action === "collect" || res.phase === "done") {
        const dr = res.double_result;
        if (dr?.outcome === "loss") { playSound("lose"); setTableMsg("💀 Busted the double — winnings lost."); }
        else { playSound("chip"); setTableMsg(`💰 Banked ${(res.payout ?? 0).toLocaleString()} Bucks.`); }
        setVp(null);
      } else if (action === "start") {
        setVp(res); playSound("flip"); setTableMsg("Pick a card higher than the dealer's! (1–4)");
      } else if (action === "pick" && res.double_result) {
        setVp(res);
        const o = res.double_result.outcome;
        if (o === "win") { playSound("win"); setTableMsg(`🎉 Won! Up to ${(res.payout ?? 0).toLocaleString()} — go again or collect?`); }
        else { playSound("flip"); setTableMsg(`🤝 Tie — winnings stay at ${(res.payout ?? 0).toLocaleString()}. Go again or collect?`); }
      }
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  // Roulette: place a bet, then spin the 3D wheel to the server's number. The
  // result toast lands when the ~4s animation settles (same rules/payouts as 2D).
  async function spinRouletteBet(betType: string, value?: number) {
    if (rouletteSpinning || !inWorld) return;
    const tok = tableSeqRef.current;
    setRouletteSpinning(true);
    setTableMsg("Spinning…");
    type RouletteRes = { success: boolean; reason?: string; number: number; color: string; outcome: string; net: number };
    let res: RouletteRes | null = null;
    try {
      res = await roulettePlay(tableBet, betType, value ?? null) as unknown as RouletteRes;
    } catch { setTableMsg("Network error."); setRouletteSpinning(false); return; }
    if (!stillSeated(tok)) return;
    if (!res || !res.success) { setTableMsg(res?.reason || "Couldn't place that bet."); setRouletteSpinning(false); return; }
    const r = res;
    sceneRef.current?.spinRoulette(inWorld.x, inWorld.z, inWorld.floor ?? 0, r.number);
    playSound("flip");
    later(() => {
      // Settle timers always clear their busy flag (leaving the felt mid-spin
      // must not wedge the next table), but only the player still at THIS table
      // gets the toast and the sting.
      if (stillSeated(tok)) {
        const n = r.net;
        setTableMsg(`${r.number} ${r.color} · ${r.outcome.toUpperCase()} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
        playSound(n > 0 ? "win" : n < 0 ? "lose" : "flip");
      }
      setRouletteSpinning(false);
    }, 4200);
  }
  function placeRoulette(spec: string) {
    const [t, v] = spec.split(":");
    void spinRouletteBet(t, v !== undefined ? parseInt(v, 10) : undefined);
  }

  // ── Craps: a real multi-bet layout (in-world only) ────────────────────────
  // The !craps command takes one bet per roll, but craps_game.play() has always
  // resolved a whole {spot: amount} dict independently against a single roll.
  // At the felt you chip up as many spots as you like, then roll them all at
  // once — the wager is the SUM, and each spot settles on its own.
  const crapsTotal = Object.values(crapsBets).reduce((a, b) => a + b, 0);

  // The felt mirrors the layout state, so it's driven from an effect rather than
  // from each mutator. The mutators use functional updates (two chips pressed in
  // one frame must both land), and a functional updater must stay pure — doing
  // the GPU rebuild inside one would run it twice per press under StrictMode.
  useEffect(() => {
    if (inWorld?.screen !== "craps") return;
    const laid = CRAPS_SPOTS
      .filter((s) => (crapsBets[s.key] ?? 0) > 0)
      .map((s) => ({ label: s.label, color: s.color, amount: crapsBets[s.key] }));
    sceneRef.current?.showCrapsBets(inWorld.x, inWorld.z, inWorld.floor ?? 0, laid);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [crapsBets, inWorld]);

  /** Chip up a spot by the current bet size (stacking on what's already there). */
  function placeCrapsBet(spot: string) {
    if (dealing) return;
    const add = Math.max(1, Math.floor(tableBet));
    setCrapsBets((cur) => ({ ...cur, [spot]: (cur[spot] ?? 0) + add }));
    playSound("chip");
  }

  /** Take a single spot back down (Shift+key / shift-click). */
  function clearCrapsSpot(spot: string) {
    if (dealing) return;
    setCrapsBets((cur) => {
      if (!cur[spot]) return cur;
      const next = { ...cur };
      delete next[spot];
      return next;
    });
    playSound("click");
  }

  function clearCrapsBets() {
    if (dealing) return;
    setCrapsBets({});
    setTableMsg("");
    playSound("click");
  }

  /** Roll once and settle every placed spot. The server settles instantly; the
   *  toast lands just after the 3D dice come to rest. */
  async function rollCraps() {
    if (dealing || !inWorld) return;
    const staked = { ...crapsBets };
    if (!Object.keys(staked).length) { setTableMsg("Chip up a spot first."); return; }
    const tok = tableSeqRef.current;
    setDealing(true);
    setTableMsg("Rolling…");
    type CrapsRes = {
      success: boolean; reason?: string; dice?: [number, number]; total?: number;
      net?: number; wagered?: number;
      results?: { type: string; label: string; amount: number; multiplier: number; payout: number; won: boolean }[];
    };
    let res: CrapsRes | null = null;
    try { res = await crapsRoll(staked) as unknown as CrapsRes; }
    catch { setTableMsg("Network error."); setDealing(false); return; }
    if (!stillSeated(tok)) { setDealing(false); return; }
    if (!res?.success || !res.dice) { setTableMsg(res?.reason || "Couldn't place those bets."); setDealing(false); return; }
    const r = res, [d1, d2] = res.dice;
    sceneRef.current?.rollDice(inWorld.x, inWorld.z, inWorld.floor ?? 0, d1, d2);
    playSound("flip");
    later(() => {
      if (stillSeated(tok)) {
        const n = r.net ?? 0;
        const won = (r.results ?? []).filter((b) => b.won);
        playSound(n > 0 ? "win" : "lose");
        // Name the winners (with what each paid); a whole-layout miss says so
        // once rather than listing eight losers.
        const verdict = won.length
          ? won.map((b) => `${b.label} ${b.multiplier}× (+${b.payout.toLocaleString()})`).join(" · ")
          : "no spots hit";
        setTableMsg(`🎲 ${d1} + ${d2} = ${r.total} · ${verdict} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
        // The layout is paid and gone — clearing it takes the chips off the felt
        // too, so the next roll starts from an empty table rather than silently
        // re-staking what already settled.
        setCrapsBets({});
      }
      setDealing(false);
      // The dice are at rest by DICE_DUR (1.4s) — this lands just after, so you
      // read the roll off the felt and the toast only confirms it.
    }, 1600);
  }

  // Mines: deal a fresh minefield onto the felt. A held hand from a crashed/left
  // session blocks new deals server-side — settle it as the loss it already is
  // (same contract as the 2D back-guard) and deal again.
  async function dealMines() {
    if (dealing || !inWorld) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      type Res = MnView & { success: boolean; reason?: string };
      let res = await minesDeal(tableBet, mnCount) as unknown as Res;
      if (!res.success && /current game/i.test(res.reason ?? "")) {
        await forfeitGame("mines").catch(() => {});
        res = await minesDeal(tableBet, mnCount) as unknown as Res;
      }
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason || "Couldn't deal."); return; }
      sceneRef.current?.buildMinesBoard(inWorld.x, inWorld.z, inWorld.floor ?? 0);
      sceneRef.current?.setMinesCursor(12);
      setMn(res);
      setMnCursor(12);
      playSound("flip");
      setTableMsg(`${res.mine_count} mines · pick a tile — next ${res.next_multiplier}×`);
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  // Reveal the tile under the cursor: gem → keep going (or auto-cash on a full
  // clear), mine → the whole minefield flips and the stake is gone.
  async function mnReveal(idx: number) {
    if (dealing || !mn || mn.revealed.includes(idx)) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      type Res = MnView & { success: boolean; reason?: string };
      const res = await minesReveal(idx) as unknown as Res;
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason || "Couldn't reveal."); return; }
      if (res.busted) {
        (res.mines ?? []).forEach((m) => sceneRef.current?.setMinesTile(m, "mine"));
        playSound("lose");
        setTableMsg(`💣 BOOM · −${mn.bet.toLocaleString()} Bucks`);
        setMn(null); // the blown board stays on the felt until the next deal
        return;
      }
      sceneRef.current?.setMinesTile(idx, "safe");
      if (res.resolved) { // cleared every safe tile — auto cash-out
        (res.mines ?? []).forEach((m) => sceneRef.current?.setMinesTile(m, "mine"));
        const n = res.result?.net ?? 0;
        playSound("win");
        setTableMsg(`🏆 CLEARED · ${res.result?.multiplier}× · +${n.toLocaleString()} Bucks`);
        setMn(null);
        return;
      }
      playSound("chip");
      setMn(res);
      setTableMsg(`💎 ${res.revealed.length} safe · ${res.multiplier}× · next ${res.next_multiplier}× · C cash out`);
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  async function mnCashOut() {
    if (dealing || !mn || mn.revealed.length === 0) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      type Res = MnView & { success: boolean; reason?: string };
      const res = await minesCashout() as unknown as Res;
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason || "Couldn't cash out."); return; }
      (res.mines ?? []).forEach((m) => sceneRef.current?.setMinesTile(m, "mine"));
      const n = res.result?.net ?? 0;
      playSound(n > 0 ? "win" : "flip");
      setTableMsg(`💰 Cashed out · ${res.result?.multiplier}× · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
      setMn(null);
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  // Plinko: the ball hops down the pegboard along the server's L/R path (~2.1s),
  // with a peg tick per row; the multiplier strip shows the chosen risk's buckets.
  async function dropPlinkoBet() {
    if (dealing || !inWorld) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    setTableMsg("Dropping…");
    type PlinkoRes = {
      success: boolean; reason?: string; path?: string[]; slot?: number;
      multiplier?: number; net?: number; multipliers?: number[];
    };
    let res: PlinkoRes | null = null;
    try { res = await plinkoPlay(tableBet, plinkoRisk) as unknown as PlinkoRes; }
    catch { setTableMsg("Network error."); setDealing(false); return; }
    if (!stillSeated(tok)) { setDealing(false); return; }
    if (!res?.success || !res.path) { setTableMsg(res?.reason || "Couldn't drop."); setDealing(false); return; }
    const r = res;
    sceneRef.current?.dropPlinkoBall(inWorld.x, inWorld.z, inWorld.floor ?? 0, inWorld.ry ?? 0, r.path!, r.slot ?? 4, r.multipliers ?? []);
    playSound("flip");
    for (let row = 0; row < 8; row++) later(() => { if (stillSeated(tok)) playSound("click"); }, 250 + row * 220);
    later(() => {
      if (stillSeated(tok)) {
        const n = r.net ?? 0;
        playSound(n > 0 ? "win" : "lose");
        setTableMsg(`📍 Bucket ${(r.slot ?? 4) + 1} · ${r.multiplier}× · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
      }
      setDealing(false);
    }, 2350);
  }

  // Slots: one spin — the three cabinet reels stop left-to-right on the server's
  // symbols (~1.1/1.6/2.1s), with a stop tick per reel and the toast on the last.
  async function spinSlotsBet() {
    if (dealing || !inWorld) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    setTableMsg("Spinning…");
    type SlotsRes = { success: boolean; reason?: string; reels?: string[]; multiplier?: number; net?: number };
    let res: SlotsRes | null = null;
    try { res = await slotsSpin(tableBet) as unknown as SlotsRes; }
    catch { setTableMsg("Network error."); setDealing(false); return; }
    if (!stillSeated(tok)) { setDealing(false); return; }
    if (!res?.success || !res.reels) { setTableMsg(res?.reason || "Couldn't spin."); setDealing(false); return; }
    const r = res;
    sceneRef.current?.spinSlotReels(inWorld.x, inWorld.z, inWorld.floor ?? 0, inWorld.ry ?? 0, inWorld.id, r.reels!);
    playSound("flip");
    for (const ms of [1100, 1600]) later(() => { if (stillSeated(tok)) playSound("flip"); }, ms);
    later(() => {
      if (stillSeated(tok)) {
        const n = r.net ?? 0;
        playSound(n > 0 ? "win" : "lose");
        setTableMsg(`🎰 ${r.reels!.join(" ")} · ${r.multiplier ? `${r.multiplier}× · ` : ""}${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
      }
      setDealing(false);
    }, 2250);
  }

  // Coin Flip: call it, then the 3D coin tosses and lands on the server's result.
  async function flipCoinBet(choice: "heads" | "tails") {
    if (dealing || !inWorld) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    setTableMsg(`Called ${choice} — flipping…`);
    let res: Awaited<ReturnType<typeof coinflip>> | null = null;
    try { res = await coinflip(choice, tableBet); }
    catch { setTableMsg("Network error."); setDealing(false); return; }
    if (!stillSeated(tok)) { setDealing(false); return; }
    if (!res?.success) { setTableMsg(res?.reason || "Couldn't place that bet."); setDealing(false); return; }
    const r = res;
    sceneRef.current?.flipCoin(inWorld.x, inWorld.z, inWorld.floor ?? 0, r.result as "heads" | "tails");
    playSound("flip");
    later(() => {
      if (stillSeated(tok)) {
        const n = r.net ?? 0;
        playSound(r.won ? "win" : "lose");
        setTableMsg(`🪙 ${String(r.result).toUpperCase()} · ${r.won ? "WIN" : "LOSS"} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
      }
      setDealing(false);
    }, 2100);
  }

  async function dealTable(side?: string) {
    if (dealing || !inWorld) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      if (inWorld.screen === "videopoker") {
        const res = await vpDeal(tableBet, vpVariant) as unknown as VpView & { success: boolean; reason?: string };
        if (!stillSeated(tok)) return;
        if (!res.success) { setTableMsg(res.reason || "Couldn't deal."); return; }
        const holds = [false, false, false, false, false];
        setVpHolds(holds);
        setVp(res);
        renderVp(res, holds);
        playSound("flip");
        setTableMsg("Hold cards (1–5), then Draw.");
        return;
      }
      if (inWorld.screen === "blackjack") {
        const res = await bjDeal(tableBet) as unknown as BjView & { success: boolean; reason?: string };
        if (!stillSeated(tok)) return;
        if (!res.success) { setTableMsg(res.reason || "Couldn't deal."); return; }
        applyBj(res);
        return;
      }
      if (inWorld.screen === "highlow") {
        // Deal the base card; the guess resolves it (see guessHL).
        const res = await hlDeal(tableBet) as unknown as { success: boolean; reason?: string; base?: Card };
        if (!stillSeated(tok)) return;
        if (!res.success) { setTableMsg(res.reason || "Couldn't deal."); return; }
        const base = res.base ?? null;
        setHlBase(base);
        sceneRef.current?.dealCards(inWorld.x, inWorld.z, inWorld.floor ?? 0, [
          { card: base, dx: 0, dz: 0.15, label: "Card" },
        ]);
        playSound("flip");
        setTableMsg("Higher or lower?");
        return;
      }
      if (inWorld.screen === "baccarat") {
        const res = await baccaratPlay(tableBet, side ?? "player") as unknown as {
          success: boolean; reason?: string; player?: Card[]; banker?: Card[];
          player_score?: number; banker_score?: number; winner?: string; net?: number;
        };
        if (!stillSeated(tok)) return;
        if (!res.success) { setTableMsg(res.reason || "Couldn't play that hand."); return; }
        // Fan each hand along the felt: banker on the far side, player near.
        const cards: TableCard[] = [];
        const lay = (hand: Card[], dz: number, label: string) => {
          const n = hand.length;
          // 0.68 spacing clears the 0.62-wide cards (0.55 grazed their edges).
          hand.forEach((c, i) => cards.push({ card: c, dz, dx: (i - (n - 1) / 2) * 0.68, label: i === 0 ? label : undefined }));
        };
        lay(res.banker ?? [], -0.5, `Banker (${res.banker_score ?? 0})`);
        lay(res.player ?? [], 0.55, `You (${res.player_score ?? 0})`);
        sceneRef.current?.dealCards(inWorld.x, inWorld.z, inWorld.floor ?? 0, cards);
        const n = res.net ?? 0;
        playSound(n > 0 ? "win" : n < 0 ? "lose" : "flip");
        setTableMsg(`${(res.winner ?? "").toUpperCase()} WINS · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
        return;
      }
      // War (default one-card duel).
      const res = await warPlay(tableBet) as unknown as {
        success: boolean; reason?: string; player?: Card; dealer?: Card; outcome?: string; net?: number;
      };
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason || "Couldn't play that hand."); return; }
      sceneRef.current?.dealCards(inWorld.x, inWorld.z, inWorld.floor ?? 0, [
        { card: res.player ?? null, dx: -0.7, dz: 0.15, label: "You" },
        { card: res.dealer ?? null, dx: 0.7, dz: 0.15, label: "Dealer" },
      ]);
      const n = res.net ?? 0;
      playSound(n > 0 ? "win" : n < 0 ? "lose" : "flip");
      setTableMsg(`${(res.outcome ?? "").toUpperCase()} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  // High-Low: resolve the active round with one higher/lower call, then lay the
  // base + drawn card side by side on the felt.
  async function guessHL(direction: "higher" | "lower") {
    if (dealing || !inWorld) return;
    const tok = tableSeqRef.current;
    setDealing(true);
    try {
      const res = await hlGuess(direction) as unknown as {
        success: boolean; reason?: string;
        result?: { outcome: string; net: number; direction: string; next: Card; base: Card };
      };
      if (!stillSeated(tok)) return;
      if (!res.success) { setTableMsg(res.reason || "Couldn't play that guess."); return; }
      const r = res.result;
      if (r) {
        sceneRef.current?.dealCards(inWorld.x, inWorld.z, inWorld.floor ?? 0, [
          { card: r.base, dx: -0.5, dz: 0.15, label: "Base" },
          { card: r.next, dx: 0.5, dz: 0.15, label: "Next" },
        ]);
        const n = r.net;
        playSound(n > 0 ? "win" : n < 0 ? "lose" : "flip");
        setTableMsg(`${r.next.rank}${r.next.suit} · ${r.outcome.toUpperCase()} · ${n >= 0 ? "+" : ""}${n.toLocaleString()} Bucks`);
      }
      setHlBase(null); // round over — back to Deal
    } catch { setTableMsg("Network error."); }
    finally { setDealing(false); }
  }

  function leaveTable() {
    // Shared table: give the seat back (an undealt bet refunds server-side; a
    // dealt hand auto-stands and still settles at payout).
    if (inWorld?.shared) sendFloorMsg({ type: "table_leave" });
    // Settle any HELD server-side hand on the way out. Blackjack, high-low,
    // video poker and mines each keep one open hand per user, and the server
    // refuses a fresh deal while one exists ("Finish your current hand first").
    // Only mines used to be settled here, so walking away mid-hand from the
    // other three wedged that game for the rest of the session with no in-world
    // way to clear it. Forfeiting is also the anti-abuse contract: you can't
    // look at a bad hand (or an unfavourable video-poker dealer card) and bail.
    //
    // Called unconditionally rather than on a live local view: it's idempotent
    // server-side (forfeited:false when nothing is held), so it doubles as the
    // repair path for a hand stranded by an earlier crash or reload.
    const held = !inWorld?.shared ? HELD_HAND_GAMES[inWorld?.screen ?? ""] : undefined;
    if (held) {
      void forfeitGame(held)
        // A forfeited video-poker double COLLECTS banked winnings, so the wallet
        // can move on the way out — don't leave a stale balance on screen.
        .then((r) => { if (r?.forfeited) requestWalletRefresh(); })
        .catch(() => {});
    }
    setMn(null);
    // An unrolled craps layout was never wagered (the server only takes the
    // stake on the roll), so walking away simply discards it.
    setCrapsBets({});
    sceneRef.current?.clearTableCards();
    sceneRef.current?.clearTableFocus();
    sceneRef.current?.setPlayingStation(null);
    setInWorld(null);
    setTableMsg("");
    setHlBase(null);
    setBj(null);
    setVp(null);
    setRouletteSpinning(false);
  }

  useEffect(() => { try { localStorage.setItem("vp-variant", vpVariant); } catch { /* nicety */ } }, [vpVariant]);
  useEffect(() => { try { localStorage.setItem("plinko-risk", plinkoRisk); } catch { /* nicety */ } }, [plinkoRisk]);
  useEffect(() => { try { localStorage.setItem("mines-count", String(mnCount)); } catch { /* nicety */ } }, [mnCount]);

  return {
    bj, bjAct, clearCrapsBets, clearCrapsSpot, crapsBets, crapsTotal,
    dealMines, dealTable, dealing, dropPlinkoBet,
    flipCoinBet, fmtCard, guessHL, hlBase, inWorld, leaveTable,
    mn, mnCashOut, mnCount, mnCursor, mnReveal, placeCrapsBet, placeRoulette,
    placeSharedBet, plinkoRisk, rollCraps, rouletteSpinning, rouletteStraight, setBj,
    setHlBase, setInWorld, setMn, setMnCount, setMnCursor, setPlinkoRisk,
    setRouletteSpinning, setRouletteStraight, setTableBet, setTableMsg, setTables, setVp,
    setVpVariant, sharedAct, spinSlotsBet, tableBet, tableMsg, tables,
    toggleVpHold, vp, vpDoubleAct, vpDrawHand, vpHolds, vpVariant,
  };
}
