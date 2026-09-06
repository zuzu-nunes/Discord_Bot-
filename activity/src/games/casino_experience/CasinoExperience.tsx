import { useCallback, useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import { PerfOverlay, initialPerfVisible } from "../../components/PerfOverlay";
import { playSound } from "../../sounds";
import { suspendThemeFx } from "../../themeFx";
import {
  CasinoScene, EMOTES, presetQuality, DEFAULT_QUALITY, BRIGHTNESS_PCT_RANGE,
  type BathroomNear, type QualitySettings, type QualityPreset, type ReflectionLevel, type ToneMapCurve,
} from "./scene";
import { DEFAULT_LOOK, normalizeLook } from "./avatars";
import { loadWorldStyle, saveWorldStyle, setWorldStyle as setSceneWorldStyle, type WorldStyle } from "./worldStyle";
import { type Station } from "./stations";
import { Minimap } from "./Minimap";
import type { AvatarLook, FloorSnapshot, FloorPlayer, RaceView } from "./types";
import { type ViceItem } from "./vices";
import {
  SUBSTANCE_BY_ID,
} from "./substances";
import { PLAYLIST, DANCE_STYLES } from "./nightclub-playlist";
import { buyVice, pullFireAlarm, roadkillFine, tossTrashPrize, buySubstance, getSubstanceState, useSubstanceItem, buyBuzzDrink, stripTip, requestWalletRefresh } from "../../api";
import type { SubstanceStateResult } from "../../api";
import { startZoneAlarm, stopZoneAlarm } from "../../alarmAudio";

/** An active drink/drug effect on the local player (drives the screen FX + HUD). */
interface ActiveVice { uid: number; item: ViceItem; endsAt: number; }
let viceUid = 0;

const STORAGE_REDUCE_FX = "casino-reduce-sub-fx";

/** The cashier's quip about how the player's session is going (net Bucks). */
function cashierQuip(net: number): string {
  const n = Math.abs(Math.round(net)).toLocaleString();
  if (net > 50) return `Nice day for you! Up ${n} Bucks. 😎`;
  if (net < -50) return `Better luck tomorrow, friend. Down ${n}. 🫤`;
  return `Break even so far — the night's young! 🎲`;
}

// Existing Activity games launched from a station. They each take {session,
// onBack}; onBack returns to the floor without dropping the floor connection.
import { Slots } from "../slots/Slots";
import { Blackjack } from "../blackjack/Blackjack";
import { Roulette } from "../roulette/Roulette";
import { Craps } from "../craps/Craps";
import { XtremeHoldem } from "../xtreme/XtremeHoldem";
import { VideoPoker } from "../videopoker/VideoPoker";
import { Mines } from "../mines/Mines";
import { Plinko } from "../plinko/Plinko";
import { PokerRoom } from "../poker/PokerRoom";
import { Baccarat } from "../baccarat/Baccarat";
import { Keno } from "../keno/Keno";
import { Scratch } from "../scratch/Scratch";
import { HorseRace } from "../horserace/HorseRace";
import { CoinFlip } from "../coinflip/CoinFlip";
import { HighLow } from "../highlow/HighLow";
import { War } from "../war/War";
import { Wordle } from "../wordle/Wordle";
import { PokerTourney } from "../pokertourney/PokerTourney";
// Phase 3 — non-game interactables (cashier / ATM, back office, info wall).
import { BankView } from "../../screens/BankView";
import { Shop } from "../../screens/Shop";
import { Lottery } from "../../screens/Lottery";
import { Admin } from "../../screens/Admin";
import { GameControl } from "../../screens/GameControl";
import { ServiceHealth } from "../../screens/ServiceHealth";
import { GameStats } from "../../screens/GameStats";
import { Leaderboard } from "../../screens/Leaderboard";
import { Profile } from "../../screens/Profile";
import { Overwatch } from "../../screens/Overwatch";
import { Fortnite } from "../../screens/Fortnite";
import { Music } from "../../screens/Music";
import { MusicSearch } from "../../screens/MusicSearch";
import { Help } from "../../screens/Help";
import { BugReport } from "../../screens/BugReport";
import { AiChat } from "../../screens/AiChat";
import { Quests } from "../quests/Quests";
import { DrivingSim } from "../driving/DrivingSim";
import { Rummy } from "../rummy/Rummy";
import { Cribbage } from "../cribbage/Cribbage";
import { Risk } from "../risk/Risk";
import { Battleship } from "../battleship/Battleship";
import { LiarsDice } from "../liarsdice/LiarsDice";
import { Wavelength } from "../wavelength/Wavelength";
import { Imposter } from "../imposter/Imposter";
import { Codenames } from "../codenames/Codenames";
import { Gauntlet } from "../gauntlet/Gauntlet";
import { Tower } from "../tower/Tower";
import { Crossy } from "../crossy/Crossy";
import { AimTrainer } from "../aimtrainer/AimTrainer";
import { P2048 } from "../p2048/P2048";
import { Solitaire } from "../solitaire/Solitaire";
import { Dogbowl } from "../dogbowl/Dogbowl";
import { Trivia } from "../trivia/Trivia";
import { Wrestle } from "../wrestle/Wrestle";
import { Royale } from "../royale/Royale";
import { PropHunt } from "../prophunt/PropHunt";
import { OrbitalGolf } from "../orbital_golf/OrbitalGolf";
import { Pets } from "../pets/Pets";
import { PetTourney } from "../pettourney/PetTourney";
import { Derby } from "../derby/Derby";
import { MarbleRace } from "../marble/MarbleRace";
import { adminWhoami, getPlayerLeaderboard, getProfile } from "../../api";
import { useManagedTimeout } from "./hooks/useManagedTimeout";
import { useInWorldGames } from "./hooks/useInWorldGames";
import { FeltHud } from "./ui/FeltHud";
import { SubstanceMenus } from "./ui/SubstanceMenus";
import { KartHud } from "./ui/KartHud";
import { MINES_COUNTS, PLINKO_RISKS, VP_VARIANTS } from "./inWorldConstants";
import { GraphicsPanel } from "./ui/GraphicsPanel";
import { CustomizePanel } from "./ui/CustomizePanel";
import "./casino_experience.css";

const GAME_COMPONENTS: Record<string, (p: { session: Session; onBack: () => void }) => JSX.Element> = {
  poker: PokerRoom,
  slots: Slots, blackjack: Blackjack, roulette: Roulette, craps: Craps,
  xtreme: XtremeHoldem, videopoker: VideoPoker, mines: Mines, plinko: Plinko,
  baccarat: Baccarat, keno: Keno, scratch: Scratch, horserace: HorseRace,
  coinflip: CoinFlip, highlow: HighLow, war: War, wordle: Wordle,
  pokertourney: PokerTourney,
  // Interactables that open economy / info / admin screens as overlays.
  bank: BankView, shop: Shop, lottery: Lottery, leaderboard: Leaderboard, profile: Profile,
  admin: Admin, gamecontrol: GameControl, health: ServiceHealth, gamestats: GameStats,
  overwatch: (p) => <Overwatch {...p} mode="info" />,
  fortnite: (p) => <Fortnite {...p} mode="info" />,
  music: Music, musicsearch: MusicSearch, quests: Quests, aichat: AiChat, bugreport: BugReport,
  help: (p) => <Help onBack={p.onBack} />,
  driving: (p) => <DrivingSim onBack={p.onBack} />,
  rummy: Rummy, cribbage: Cribbage, risk: Risk, battleship: Battleship, liarsdice: LiarsDice,
  wavelength: Wavelength, imposter: Imposter, codenames: Codenames, gauntlet: Gauntlet,
  tower: Tower, crossy: Crossy, aimtrainer: AimTrainer, p2048: P2048, solitaire: Solitaire,
  dogbowl: Dogbowl, trivia: Trivia, wrestle: Wrestle, royale: Royale, prophunt: PropHunt,
  orbital_golf: OrbitalGolf, pets: Pets, pettourney: PetTourney, derby: Derby, marble: MarbleRace,
  overwatchquiz: (p) => <Overwatch {...p} mode="quiz" />,
  fortnitequiz: (p) => <Fortnite {...p} mode="quiz" />,
};

const LOOK_KEY = "casino-avatar";
function loadLook(): AvatarLook {
  try {
    return normalizeLook(JSON.parse(localStorage.getItem(LOOK_KEY) || "null"));
  } catch {
    return { ...DEFAULT_LOOK };
  }
}

const QUALITY_KEY = "casino-quality";
/** Bump when a shipped default turns out to be wrong. Saved settings are written
 *  back on mount, so anyone who has loaded the experience once has the old
 *  default baked into localStorage — where it outranks the new one forever.
 *  Changing a default is therefore only half a fix; the keys listed for the bump
 *  get dropped from the saved set so the new default actually applies. */
const QUALITY_VERSION = 2;
/** Settings reset by each version bump. v2: `motes` shipped on and immediately
 *  read as falling snow, so every client that saw it has `motes: true` stored. */
const QUALITY_RESET_ON_UPGRADE: Record<number, (keyof QualitySettings)[]> = {
  2: ["motes"],
};

function loadQuality(): QualitySettings {
  try {
    const saved = JSON.parse(localStorage.getItem(QUALITY_KEY) || "null");
    if (saved && typeof saved === "object" && typeof saved.pixelRatioCap === "number") {
      const from = typeof saved.v === "number" ? saved.v : 1;
      for (let v = from + 1; v <= QUALITY_VERSION; v++) {
        for (const key of QUALITY_RESET_ON_UPGRADE[v] ?? []) delete saved[key];
      }
      return { ...DEFAULT_QUALITY, ...saved, v: QUALITY_VERSION } as QualitySettings;
    }
  } catch { /* fall through */ }
  return { ...DEFAULT_QUALITY, v: QUALITY_VERSION };
}


// Canned spectator comment lines — index-only over the wire. ORDER must match the
// server's _STRIP_SAY_LINES (cogs/activity_api.py).
const STRIP_SAY_LINES = ["🔥🔥", "Damn! 😳", "Get it! 😈", "Woooo! 🙌", "👀👀", "Lucky! 😏", "Yeahhh! 🥵", "Work it! 💸", "No way 😮", "💦💦"];






/** True when a key event is aimed at a text field (chat / bet input). The
 *  capture-phase game-key handlers must let the field own its keystrokes. */
function typingInField(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA");
}

export function CasinoExperience({ session, onBack }: { session: Session; onBack: () => void }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<CasinoScene | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const lookRef = useRef<AvatarLook>(loadLook());
  // All the "clear this notice in Ns" timers below go through this so unmount
  // cancels them — most are fired from event handlers and socket callbacks with
  // no useEffect cleanup to hang them on. See useManagedTimeout.
  const later = useManagedTimeout();
  const youRef = useRef<string>(""); // our own player id, from each floor snapshot

  const [near, setNear] = useState<Station | null>(null);
  const [active, setActive] = useState<Station | null>(null);
  const [look, setLook] = useState<AvatarLook>(lookRef.current);
  const [showCustomize, setShowCustomize] = useState(false);
  const [confirmExit, setConfirmExit] = useState(false);
  const [nearVice, setNearVice] = useState<"bar" | "dealer" | null>(null);
  const [vices, setVices] = useState<ActiveVice[]>([]);
  const [buying, setBuying] = useState<string | null>(null);
  const [intensity, setIntensity] = useState(0);

  // ── Substance system state ────────────────────────────────────────────────
  const [subState, setSubState] = useState<SubstanceStateResult | null>(null);
  // No "safety" member: safety items are sold from inside the bar and dealer
  // menus (see SubstanceMenus), never from a menu of their own. The value was
  // in the union but nothing ever set it and nothing rendered it.
  const [subMenu, setSubMenu] = useState<"dealer_sub" | "bar_buzz" | null>(null);
  const [subErr, setSubErr] = useState("");
  const [chaosToast, setChaosToast] = useState("");
  const [inMedbay, setInMedbay] = useState(false);
  const [reduceFx, setReduceFx] = useState(() => localStorage.getItem(STORAGE_REDUCE_FX) === "1");
  const subStateRef = useRef<SubstanceStateResult | null>(null);

  // ── Nightclub mode ────────────────────────────────────────────────────────
  const [currentDance, setCurrentDance] = useState<string | null>(null);
  const [showDancePick, setShowDancePick] = useState(false);
  const [currentRoom, setCurrentRoom] = useState<string | null>(null);
  const [trackIdx, setTrackIdx] = useState(0);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [notice, setNotice] = useState("");
  const [nearCashier, setNearCashier] = useState(false);
  const [nearAlarm, setNearAlarm] = useState(false);
  const [nearSeat, setNearSeat] = useState(false);
  // Interactive strippers: a female's Yes/No proposition, and standing by the male
  // stripper (player-initiated dance).
  const [stripperOffer, setStripperOffer] = useState<{ kind: "lap" | "follow" | "spill" | "private3" | "bj"; name?: string } | null>(null);
  const [faceSpill, setFaceSpill] = useState(false); // patron's-eye "spill mess" overlay (white drips)
  const [climaxPulse, setClimaxPulse] = useState(false); // warm heartbeat vignette at climax
  const [actControls, setActControls] = useState<{ positions: { id: string; label: string }[]; current: string } | null>(null); // sex-act position picker + finish
  const [actHype, setActHype] = useState<number | null>(null); // crowd applause/tip meter (0..1)
  const [nearStripper, setNearStripper] = useState(false);
  const [nearRoamer, setNearRoamer] = useState(false); // near a roaming stripper (E to get a dance)
  const [inStripClub, setInStripClub] = useState(false);
  const [inStripRoom, setInStripRoom] = useState<number | null>(null); // private room the player is inside (spectator HUD)
  const [localNude, setLocalNude] = useState(false);
  const [nearBathroom, setNearBathroom] = useState<BathroomNear | null>(null);
  // Paper-towel toss: the scene owns aim (mouse) / power (scroll) / throw (click);
  // React just shows the control hint + the result toast.
  const [tossing, setTossing] = useState(false);
  const [tossResult, setTossResult] = useState<null | "swish" | "miss">(null);
  const [sitting, setSitting] = useState(false);
  const [showEmotes, setShowEmotes] = useState(false);
  const [confirmAlarm, setConfirmAlarm] = useState(false);
  const [pulling, setPulling] = useState(false);
  const [alarmOn, setAlarmOn] = useState(false);
  const [alarmAudible, setAlarmAudible] = useState(false); // player within range of an active alarm
  const [elevator, setElevator] = useState<{ mode: "call" | "ride"; floors: number[]; current: number; dest: number; moving: boolean } | null>(null);
  const [net, setNet] = useState<number | null>(null);
  const startNetRef = useRef<number | null>(null);
  const [, forceTick] = useState(0);
  const [count, setCount] = useState(1);
  const [occ, setOcc] = useState(0);
  const [floor, setFloor] = useState(0);
  const [error, setError] = useState("");
  const [perf, setPerf] = useState(initialPerfVisible);
  const [quality, setQuality] = useState<QualitySettings>(loadQuality);
  const [showGraphics, setShowGraphics] = useState(false);
  const qualityRef = useRef<QualitySettings>(quality);
  // World style (vegas / anime). Unlike the quality settings this cannot be
  // applied to a live scene — the trees, roofs and colour palette are baked in
  // at build time — so changing it bumps sceneEpoch, which is the mount effect's
  // only dependency and therefore tears the scene down and builds a new one.
  const [worldStyle, setWorldStyleState] = useState<WorldStyle>(loadWorldStyle);
  const [sceneEpoch, setSceneEpoch] = useState(0);
  const [restyling, setRestyling] = useState(false);
  // The mount effect reads the style off this ref, not the state: the effect
  // deliberately depends on sceneEpoch alone, and the ref guarantees the new
  // scene sees the new style however React batches the two updates.
  const worldStyleRef = useRef<WorldStyle>(worldStyle);

  const activeRef = useRef<Station | null>(null);
  activeRef.current = active;
  const nearRef = useRef<Station | null>(null);
  nearRef.current = near;
  const nearViceRef = useRef<"bar" | "dealer" | null>(null);
  nearViceRef.current = nearVice;
  const nearAlarmRef = useRef(false);
  nearAlarmRef.current = nearAlarm;
  const elevatorRef = useRef<typeof elevator>(null);
  elevatorRef.current = elevator;
  const nearSeatRef = useRef(false);
  nearSeatRef.current = nearSeat;
  const nearStripperRef = useRef(false);
  nearStripperRef.current = nearStripper;
  const nearRoamerRef = useRef(false);
  nearRoamerRef.current = nearRoamer;
  const inStripClubRef = useRef(false);
  inStripClubRef.current = inStripClub;
  const localNudeRef = useRef(false);
  localNudeRef.current = localNude;
  const nearBathroomRef = useRef<BathroomNear | null>(null);
  nearBathroomRef.current = nearBathroom;
  const sittingRef = useRef(false);
  sittingRef.current = sitting;
  // 20s auto-stop timer for the active alarm (the Code-3 horn loop lives in the
  // fireAlarm module), so we can clear it if re-pulled or the component unmounts.
  const alarmEndRef = useRef<number | null>(null);
  const playersRef = useRef<FloorPlayer[]>([]);

  // Run the 20s alarm A/V show (siren audio + red screen flash) for a zone. Shared
  // by the local pull and by mirroring a remote player's pull, so a nearby player's
  // pulled alarm looks/sounds the same as your own. The scene handles the 3D strobes.
  const runAlarmFx = useCallback((zone: string) => {
    setAlarmOn(true);
    startZoneAlarm(zone); // casino → voice evac; strip building → SpectrAlert horn
    if (alarmEndRef.current !== null) window.clearTimeout(alarmEndRef.current);
    alarmEndRef.current = later(() => {
      setAlarmOn(false);
      stopZoneAlarm();
      alarmEndRef.current = null;
    }, 20000);
  }, []);

  const rc = useReconnect(() => connect(), () => {});

  // Send a raw message up the floor socket (strip tip / canned comment / chat).
  const sendFloorMsg = useCallback((m: unknown) => {
    const ws = wsRef.current;
    const t = (m as { type?: string })?.type ?? "";
    if (t.startsWith("strip_engage")) {
      console.debug("[ce] ws send " + JSON.stringify(m) + " readyState=" + (ws ? ws.readyState : "no-ws"));
    }
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(m));
    else console.warn("[ce] ws DROP " + JSON.stringify(m) + " readyState=" + (ws ? ws.readyState : "no-ws"));
  }, []);

  // Every at-the-felt game lives in this hook — see hooks/useInWorldGames.ts.
  const games = useInWorldGames({ sceneRef, youRef, later, sendFloorMsg });
  const {
    bj, bjAct, clearCrapsBets, clearCrapsSpot, crapsBets, dealMines, dealTable, dealing, dropPlinkoBet,
    flipCoinBet, guessHL, hlBase, inWorld, leaveTable,
    mn, mnCashOut, mnCount, mnCursor, mnReveal, placeCrapsBet, placeRoulette,
    placeSharedBet, plinkoRisk, rollCraps, rouletteSpinning, setBj,
    setHlBase, setInWorld, setMn, setMnCount, setMnCursor, setPlinkoRisk,
    setRouletteSpinning, setTableBet, setTableMsg, setTables, setVp,
    setVpVariant, sharedAct, spinSlotsBet, tableBet, tables,
    toggleVpHold, vp, vpDoubleAct, vpDrawHand, vpHolds, vpVariant,
  } = games;

  // ── Proximity chat: Enter/T opens the input; lines show as 3D balloons over
  // the sender (scene) plus this fading log strip (readable at any distance the
  // server relays — same floor, within earshot). ──
  // Minimap visibility (M toggles; persisted). Default ON for discoverability.
  const [showMap, setShowMap] = useState(() => {
    try { return localStorage.getItem("ce-minimap") !== "0"; } catch { return true; }
  });
  const toggleMap = useCallback(() => {
    setShowMap((v) => {
      const next = !v;
      try { localStorage.setItem("ce-minimap", next ? "1" : "0"); } catch { /* nicety */ }
      return next;
    });
  }, []);

  // Background GPU warm-up indicator (shader prewarm / texture streaming).
  const [sceneBusy, setSceneBusy] = useState(false);

  // ── Apex kart races: server race block from each snapshot + own pid ──
  // The lobby creator picks the lap count (cycled chip, persisted).
  const [raceLaps, setRaceLaps] = useState(() => {
    try { return Number(localStorage.getItem("ce-race-laps")) || 3; } catch { return 3; }
  });
  const cycleRaceLaps = () => setRaceLaps((n) => {
    const next = ({ 1: 3, 3: 5, 5: 7, 7: 10, 10: 1 } as Record<number, number>)[n] ?? 3;
    try { localStorage.setItem("ce-race-laps", String(next)); } catch { /* nicety */ }
    return next;
  });
  const [race, setRace] = useState<RaceView | null>(null);
  const prevRaceState = useRef<string | null>(null);
  useEffect(() => {
    const s = race?.state ?? null;
    const mine = race?.entrants.some((e) => e.pid === youRef.current) ?? false;
    if (prevRaceState.current === "counting" && s === "running" && mine) {
      setNotice("🟢 GO!");
      later(() => setNotice(""), 1600);
      playSound("win");
    }
    // Podium payout toast (multiplayer races; server scales by grid size).
    if (prevRaceState.current === "running" && s === "results" && mine) {
      later(() => {
        const me = race?.entrants.find((e) => e.pid === youRef.current);
        if (me?.prize) {
          setNotice(`🏆 P${me.place} — you won ${me.prize.toLocaleString()} Bucks!`);
          later(() => setNotice(""), 4200);
          playSound("win");
          requestWalletRefresh();
        }
      }, 600); // give the settle task a beat to land the (buff-scaled) prize
    }
    prevRaceState.current = s;
  }, [race]);

  // ── Apex go-karts: mount prompt + ride telemetry HUD ──
  const [nearKart, setNearKart] = useState(false);
  // Renting at reception vs taking a kart off the pit lane — same action, but
  // the prompt should say which.
  const [nearKartDesk, setNearKartDesk] = useState(false);
  const nearKartRef = useRef(false); nearKartRef.current = nearKart;
  const [kartHud, setKartHud] = useState<{
    speed: number; drifting?: boolean; lapMs: number | null; lastMs: number | null; bestMs: number | null;
    deltaMs?: number | null; draft?: number; sectorIdx?: number; sectorBest?: boolean;
    sectors?: (number | null)[];
  } | null>(null);
  const kartRef = useRef(false); kartRef.current = kartHud !== null;

  const [chatOpen, setChatOpen] = useState(false);
  const [chatDraft, setChatDraft] = useState("");
  const [chatLog, setChatLog] = useState<{ id: number; name: string; text: string }[]>([]);
  const chatSeq = useRef(0);
  const pushChatLine = useCallback((name: string, text: string) => {
    const id = ++chatSeq.current;
    setChatLog((l) => [...l.slice(-5), { id, name, text }]);
    later(() => setChatLog((l) => l.filter((e) => e.id !== id)), 9000);
  }, []);
  const sendChatDraft = useCallback((draft: string) => {
    const text = draft.trim().slice(0, 120);
    setChatDraft("");
    setChatOpen(false);
    if (text) {
      sendFloorMsg({ type: "chat", text });
      // Instant sender feedback — don't wait for the server echo.
      sceneRef.current?.showLocalChatBubble(text);
    }
  }, [sendFloorMsg]);

  const connect = useCallback(() => {
    if (wsRef.current) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/casino_floor`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username, look: lookRef.current };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
    };
    ws.onmessage = (ev) => {
      let data: unknown;
      try { data = JSON.parse(ev.data); } catch { return; }
      rc.onMessage(data);
      const msg = data as FloorSnapshot | { type: string; [k: string]: unknown };
      if (String(msg.type).startsWith("strip_engage")) console.debug("[ce] ws recv " + JSON.stringify(msg));
      if (msg.type === "error") { setError(String((msg as { error?: string }).error ?? "")); return; }
      if (msg.type === "snapshot") {
        const snap = msg as FloorSnapshot;
        setError("");
        playersRef.current = snap.players;
        youRef.current = snap.you;
        setCount(snap.players.length || 1);
        // PERF: stable identities when idle — a fresh {} / race object per
        // 12 Hz snapshot re-rendered the whole component tree constantly
        // (mounting GC pressure read as worsening stutter while karting).
        setTables((prev) => (snap.tables && Object.keys(snap.tables).length ? snap.tables : (Object.keys(prev).length ? {} : prev)));
        sceneRef.current?.applySnapshot(snap.players, snap.you, snap.strippers, snap.traffic_t);
        sceneRef.current?.applyRace(snap.race ?? null);
        setRace((prev) => (snap.race ? snap.race : prev === null ? prev : null));
      } else if (msg.type === "table_no") {
        const why = String(msg.reason ?? "");
        setTableMsg(
          why === "funds" ? "Not enough Bucks for that bet."
          : why === "table_full" ? "Table's full — 5 seats max."
          : why === "already_seated" ? "You're already at another table."
          : why === "already_bet" ? "One bet per round."
          : why === "not_betting" ? "Betting is closed — next round soon."
          : why === "not_your_turn" ? "Not your turn."
          : why === "cannot_double" ? "Double is only on your first two cards."
          : why === "bad_amount" ? "Bet must be 1 – 1,000,000."
          : "Can't do that right now.");
      } else if (msg.type === "table_ok") {
        if (msg.action === "bet") {
          playSound("chip");
          requestWalletRefresh();
          setTableMsg(`Bet placed — ${(Number(msg.amount) || 0).toLocaleString()} Bucks. Good luck!`);
        }
      } else if (msg.type === "strip_engage_ok") {
        sceneRef.current?.onStripEngageResult(String(msg.sid), true);
      } else if (msg.type === "strip_engage_no") {
        sceneRef.current?.onStripEngageResult(String(msg.sid), false);
        // Surface the rejection — a silent no made "E does nothing" undebuggable.
        setNotice(String(msg.reason) === "busy" ? "She's with someone right now. 😏" : "She's not available right now.");
        later(() => setNotice(""), 2400);
      } else if (msg.type === "strip_fx") {
        sceneRef.current?.playStripFx(Number(msg.room) || 0, String(msg.kind ?? "tip"));
        playSound("win");
      } else if (msg.type === "strip_comment") {
        sceneRef.current?.showRemoteComment(String(msg.pid), String(msg.text ?? ""));
      } else if (msg.type === "chat") {
        sceneRef.current?.showChatBubble(String(msg.pid), String(msg.text ?? ""));
        pushChatLine(String(msg.name ?? "???"), String(msg.text ?? ""));
      } else if (msg.type === "strip_tip_ok") {
        requestWalletRefresh();
        setNotice(`💸 You tipped the performer ${(Number(msg.amount) || 0).toLocaleString()} Bucks!`);
        later(() => setNotice(""), 2600);
      } else if (msg.type === "strip_tip_no") {
        const why = String(msg.reason ?? "");
        setNotice(why === "funds" ? "Not enough Bucks to tip." : why === "cooldown" ? "Easy, big spender — wait a sec." : why === "no_performer" ? "Nobody's performing in here." : "Can't tip right now.");
        later(() => setNotice(""), 2600);
      }
    };
    ws.onclose = () => { wsRef.current = null; rc.onClose(); };
    ws.onerror = () => setError("Connection error");
  }, [session, rc]);

  // Mount the 3D scene + connect. Re-runs ONLY when sceneEpoch changes, which
  // happens on a world-style switch — the teardown/rebuild below is exactly the
  // remount a style change needs, including a fresh floor connection, so it goes
  // through this same path rather than a second, parallel build.
  useEffect(() => {
    if (!containerRef.current) return;
    suspendThemeFx(true);
    setSceneWorldStyle(worldStyleRef.current); // read by every decor builder below
    const scene = new CasinoScene(containerRef.current, {
      quality: qualityRef.current,
      onNear: setNear,
      onBusy: setSceneBusy,
      onNearKart: (near: boolean, atDesk: boolean) => { setNearKart(near); setNearKartDesk(atDesk); },
      onKart: setKartHud,
      onKartLap: (ms, best) => {
        const fmt = `${(ms / 1000).toFixed(2)}s`;
        setNotice(best ? `🏁 New best lap — ${fmt}!` : `🏁 Lap ${fmt}`);
        later(() => setNotice(""), 2600);
        playSound(best ? "win" : "click");
      },
      onExitRequest: () => setConfirmExit(true),
      onNearVice: setNearVice,
      onNearCashier: setNearCashier,
      onNearAlarm: setNearAlarm,
      onNearSeat: setNearSeat,
      onStripperOffer: setStripperOffer,
      onFaceSpill: () => { setFaceSpill(true); later(() => setFaceSpill(false), 4200); },
      onClimax: () => { setClimaxPulse(true); later(() => setClimaxPulse(false), 1500); },
      onActControls: setActControls,
      onActHype: setActHype,
      onNearStripper: setNearStripper,
      onNearRoamer: setNearRoamer,
      onForceDress: () => setLocalNude(false),
      onStripClub: (inClub) => { setInStripClub(inClub); if (!inClub && sceneRef.current?.isLocalNude()) { sceneRef.current.setLocalNude(false); setLocalNude(false); } },
      onStripRoom: setInStripRoom,
      sendFloor: sendFloorMsg,
      onNearBathroom: setNearBathroom,
      onTossThrow: () => playSound("whoosh"),
      onTossEnd: (swish) => {
        setTossing(false);
        if (swish === null) return; // cancelled
        if (swish) { playSound("swish"); setTossResult("swish"); awardTossPrize(); }
        else { playSound("clank"); setTossResult("miss"); }
        later(() => setTossResult(null), 2200);
      },
      onElevator: setElevator,
      onRoomChange: (roomId) => {
        setCurrentRoom(roomId);
        // Club music follows the CLUB ANNEX levels (club0..club3) — the old
        // "nightclub" room is The Arena (wrestling ring) now.
        if (roomId?.startsWith("club")) {
          audioRef.current?.play().catch(() => {});
        } else {
          audioRef.current?.pause();
        }
      },
      onAlarmAudible: setAlarmAudible,
      onRemoteAlarm: (zone) => runAlarmFx(zone),
      onCarHit: () => {
        // Run over by an NPC car: mandatory 5,000 fine (server, may go negative) +
        // a death flash; the scene already respawned us in the courtyard.
        playSound("lose");
        sceneRef.current?.triggerOdFlash();
        roadkillFine().then((r) => {
          setNotice(`💀 SPLAT! Hit by a car — fined ${(r.fine ?? 5000).toLocaleString()} Bucks.`);
        }).catch(() => setNotice("💀 SPLAT! Hit by a car."));
        later(() => setNotice(""), 4000);
      },
    });
    // DEV: window.__ceCensus() prints the frame's draw calls grouped by source.
    (window as unknown as { __ceCensus?: (d?: boolean) => void }).__ceCensus = (d) =>
      console.table(scene.census(d));
    // DEV: names whatever three's "no image data found" warning is about.
    (window as unknown as { __ceTextures?: () => number }).__ceTextures = () => scene.auditTextures();
    // DEV: arms a one-shot probe that names the object behind three's warning.
    (window as unknown as { __ceTraceTextureWarn?: () => void }).__ceTraceTextureWarn = () => scene.traceTextureWarning();
    scene.setLocalLook(lookRef.current);
    sceneRef.current = scene;
    setRestyling(false); // the new world is up; re-enable the style buttons
    connect();

    // Report our pose to the floor at ~12 Hz.
    const poseTimer = window.setInterval(() => {
      const ws = wsRef.current;
      if (ws && ws.readyState === WebSocket.OPEN && sceneRef.current) {
        ws.send(JSON.stringify({ type: "pose", ...sceneRef.current.getLocalPose() }));
      }
      const n = nearRef.current;
      setOcc(n && sceneRef.current ? sceneRef.current.occupancy(n.id) : 0);
      setFloor(sceneRef.current?.getCurrentFloor() ?? 0);
      setSitting(sceneRef.current?.isSitting() ?? false);
    }, 80);

    return () => {
      window.clearInterval(poseTimer);
      stopZoneAlarm();
      if (alarmEndRef.current !== null) window.clearTimeout(alarmEndRef.current);
      rc.markLeaving();
      try { wsRef.current?.send(JSON.stringify({ type: "leave" })); wsRef.current?.close(); } catch { /* ignore */ }
      wsRef.current = null;
      delete (window as unknown as { __ceCensus?: (d?: boolean) => void }).__ceCensus;
      delete (window as unknown as { __ceTextures?: () => number }).__ceTextures;
      delete (window as unknown as { __ceTraceTextureWarn?: () => void }).__ceTraceTextureWarn;
      scene.dispose();
      sceneRef.current = null;
      suspendThemeFx(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sceneEpoch]);

  // Release mouse pointer-lock whenever an overlay/menu that needs the cursor is
  // open (launched games, bank/shop screens, big menus).
  // NOTE: the elevator ride deliberately does NOT release pointer-lock — doing so
  // dropped mouselook on entering the cab and (since re-locking needs a fresh user
  // gesture) never restored it on exit. Floor selection works via the number keys
  // (1-4) while locked; the on-screen buttons remain for touch. The two small
  // yes/no confirms (confirmExit / confirmAlarm) also stay locked — they're driven
  // by keyboard (Enter/Esc) below, so we don't boot the player out of mouselook.
  // The in-world table games (e.g. War) ALSO stay locked: Deal/Leave/bet are all
  // keyboard-driven (see the in-world handler below), so the player keeps mouselook
  // to look around the felt instead of being kicked out to a bare cursor.
  useEffect(() => {
    if (active || subMenu || showCustomize || showGraphics) {
      sceneRef.current?.exitPointerLock();
    }
  }, [active, subMenu, showCustomize, showGraphics]);

  // Keyboard control for the two small yes/no confirm dialogs, so they operate
  // without releasing pointer-lock (mirrors the elevator's number-key flow):
  // Enter / Y confirms the action, Escape / N cancels. The listener is gated to
  // whichever confirm is actually open, and uses capture + stopPropagation so the
  // keys don't also leak into the scene's movement handler.
  useEffect(() => {
    if (!confirmExit && !confirmAlarm) return;
    const onKey = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      if (typingInField(e)) return;
      const confirmKey = k === "enter" || k === "y";
      const cancelKey = k === "escape" || k === "n";
      if (!confirmKey && !cancelKey) return;
      e.preventDefault();
      e.stopPropagation();
      if (confirmExit) {
        if (confirmKey) { playSound("click"); onBack(); }
        else setConfirmExit(false);
      } else if (confirmAlarm) {
        if (confirmKey) { if (!pulling) pullAlarm(); }
        else setConfirmAlarm(false);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [confirmExit, confirmAlarm, pulling]);

  // Stripper Yes/No proposition: Y/Enter accepts, N/Esc declines (stays in mouselook,
  // mirroring the other small confirms). The scene runs the lap dance / lead on accept.
  useEffect(() => {
    if (!stripperOffer) return;
    const is3 = stripperOffer.kind === "spill" || stripperOffer.kind === "private3";
    const onKey = (e: KeyboardEvent) => {
      if (typingInField(e)) return;
      const k = e.key.toLowerCase();
      const yes = k === "enter" || k === "y";
      const no = k === "escape" || k === "n";
      const mid = k === "f"; // F = the middle option on a 3-option prompt (Face / Nude dance)
      if (!yes && !no && !(mid && is3)) return;
      e.preventDefault(); e.stopPropagation();
      playSound("click");
      // 3-option prompts: Y = paid option (right), F = middle, N = decline. Else answer yes/no.
      if (stripperOffer.kind === "spill") {
        if (mid) void chargeAndSpill("face");
        else if (yes) void chargeAndSpill("inside");
        else { sceneRef.current?.chooseSpill("no"); setStripperOffer(null); }
      } else if (stripperOffer.kind === "private3") {
        if (mid) { sceneRef.current?.choosePrivateAct("nude"); setStripperOffer(null); }
        else if (yes) void chargeAndHookup();
        else { sceneRef.current?.choosePrivateAct("no"); setStripperOffer(null); }
      } else { sceneRef.current?.answerStripperOffer(yes); setStripperOffer(null); }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stripperOffer]);

  /** Male "spill mess" → Inside ($500, charged via the vice flow first). On a failed charge
   *  we abort (no act) so the player is never charged for nothing / nor gets it free. */
  async function chargeAndSpill(target: "face" | "inside") {
    if (target === "face") { sceneRef.current?.chooseSpill("face"); setStripperOffer(null); return; }
    setBuying("spill_inside");
    let ok = true;
    try { const r = await buyVice("spill_inside"); if (!r.success) { setNotice(r.reason || "Not enough Bucks for that."); later(() => setNotice(""), 3000); ok = false; } }
    catch { ok = false; }
    setBuying(null);
    if (ok) sceneRef.current?.chooseSpill("inside");
    setStripperOffer(null);
  }

  /** Female private-room "Hook up" ($500, charged first; aborts cleanly on a failed charge). */
  async function chargeAndHookup() {
    setBuying("hookup");
    let ok = true;
    try { const r = await buyVice("hookup"); if (!r.success) { setNotice(r.reason || "Not enough Bucks for that."); later(() => setNotice(""), 3000); ok = false; } }
    catch { ok = false; }
    setBuying(null);
    if (ok) sceneRef.current?.choosePrivateAct("hookup");
    setStripperOffer(null);
  }

  // When the crowd hype maxes out, claim a one-shot tip payout (server caps + rate-limits).
  const tipFiredRef = useRef(false);
  useEffect(() => {
    if (actHype == null) { tipFiredRef.current = false; return; } // reset between shows
    if (actHype >= 0.99 && !tipFiredRef.current) {
      tipFiredRef.current = true;
      void (async () => {
        try {
          const r = await stripTip(actHype);
          if (r.success && r.awarded) {
            setNotice(`💵 The crowd tipped you ${r.awarded.toLocaleString()} Bucks!`);
            later(() => setNotice(""), 4000);
            requestWalletRefresh();
          }
        } catch { /* ignore */ }
      })();
    }
  }, [actHype]);

  // Sex-act controls via keys so you don't have to leave mouselook: 1/2/3 pick a position,
  // F finishes. (Movement keys still cancel the act after the grace window.)
  useEffect(() => {
    if (!actControls) return;
    const onKey = (e: KeyboardEvent) => {
      if (typingInField(e)) return;
      const k = e.key.toLowerCase();
      if (k === "f") { e.preventDefault(); e.stopPropagation(); playSound("click"); sceneRef.current?.finishAct(); return; }
      const idx = k === "1" ? 0 : k === "2" ? 1 : k === "3" ? 2 : -1;
      const p = idx >= 0 ? actControls.positions[idx] : undefined;
      if (p) { e.preventDefault(); e.stopPropagation(); playSound("click"); sceneRef.current?.setActPosition(p.id as "ride" | "reverse" | "doggy" | "seated" | "behind" | "knees"); }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [actControls]);

  // Press E (desktop) to enter the station you're at, or open the nearby
  // bar/dealer menu if you're not standing at a machine.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (activeRef.current) return;
      const k = e.key.toLowerCase();
      // Enter/T opens proximity chat. Release pointer lock first so the input
      // reliably takes keyboard focus from mouselook. The input's own handler
      // stops propagation, so this never re-fires while typing.
      if (k === "enter" || k === "t") {
        e.preventDefault();
        sceneRef.current?.exitPointerLock();
        setChatOpen(true);
        return;
      }
      if (k === "m") { toggleMap(); return; }
      if (k === "e") {
        // Interaction trace — F12 console shows exactly which branch each E
        // press takes (the roamer-engage "E does nothing" hunt).
        console.debug("[ce] E " + JSON.stringify({
          kart: kartRef.current, sitting: sittingRef.current, nearKart: nearKartRef.current,
          station: near?.id ?? null, vice: nearViceRef.current, stripper: nearStripperRef.current,
          roamer: nearRoamerRef.current, alarm: nearAlarmRef.current,
          elevator: elevatorRef.current?.mode ?? null, seat: nearSeatRef.current, bathroom: !!nearBathroomRef.current,
        }));
        if (kartRef.current) { sceneRef.current?.dismountKart(); return; }
        if (sittingRef.current) { sceneRef.current?.stand(); return; }
        // SCENE is the source of truth for mount/engage: a stale React flag
        // must never CONSUME the press on a silent no-op (that bug ate E next
        // to the sidewalk strippers whenever nearKart was stuck true).
        if (sceneRef.current?.mountKart()) { playSound("click"); return; }
        if (near) enter(near);
        else if (nearViceRef.current === "bar") setSubMenu("bar_buzz");
        else if (nearViceRef.current === "dealer") setSubMenu("dealer_sub");
        else if (nearStripperRef.current) sceneRef.current?.requestStripperDance();
        else if (sceneRef.current?.engageRoamer()) { /* claimed — verdict follows */ }
        else if (nearAlarmRef.current) setConfirmAlarm(true);
        else if (elevatorRef.current?.mode === "call") sceneRef.current?.elevatorCall();
        else if (nearSeatRef.current) sceneRef.current?.sit();
        else if (nearBathroomRef.current) useBathroom(nearBathroomRef.current);
        return;
      }
      // C — strip down / dress up (only inside the strip club).
      if (k === "c" && inStripClubRef.current) {
        const next = !localNudeRef.current;
        sceneRef.current?.setLocalNude(next); setLocalNude(next); playSound("click");
        return;
      }
      // While riding the lift, number keys select a floor (1 = ground).
      if (elevatorRef.current?.mode === "ride") {
        const n = parseInt(k, 10);
        if (!isNaN(n) && n >= 1) sceneRef.current?.elevatorSelect(n - 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [near]);

  // In-world table games (War, Baccarat, Blackjack, High-Low, Video Poker, Roulette,
  // Craps, Coin Flip, Slots): drive Deal / Leave / bet entirely from the KEYBOARD so
  // the player never has to break mouselook to click.
  // Capture-phase + stopPropagation keeps these keys out of the scene's movement
  // handler AND the E→enter(near) handler above (mirrors the elevator / confirm
  // dialogs). Bet steps by 100, or 1,000 with Shift held. The on-screen HUD buttons
  // remain for touch / unlocked play.
  useEffect(() => {
    if (!inWorld || active) return;
    const screen = inWorld.screen;
    const onKey = (e: KeyboardEvent) => {
      if (typingInField(e)) return; // bet input / chat owns its keys
      const k = e.key.toLowerCase();
      const step = e.shiftKey ? 1000 : 100;
      const stop = () => { e.preventDefault(); e.stopPropagation(); };
      const bump = (d: number) => { stop(); setTableBet((b) => Math.max(1, b + d)); };
      const deal = () => { stop(); if (!dealing) void dealTable(); };
      // Leave is universal.
      if (k === "q" || k === "escape") { stop(); leaveTable(); return; }

      // Shared multiplayer blackjack: everything is driven by the server's table
      // view. Betting → E/Space/Enter places the bet (↑↓ size it); on YOUR turn →
      // H hit / S stand / D double. Guard against typing in the bet field so the
      // arrows/letters don't double-fire while the input has focus.
      if (inWorld.shared) {
        const typing = (document.activeElement as HTMLElement | null)?.tagName === "INPUT";
        const t = tables[inWorld.id];
        const seat = t?.seats.find((s) => s.pid === youRef.current);
        if (t?.state === "acting" && t.turn === youRef.current && !typing) {
          if (k === "h") { stop(); sharedAct("hit"); }
          else if (k === "s") { stop(); sharedAct("stand"); }
          else if (k === "d" && (seat?.cards.length ?? 0) === 2) { stop(); sharedAct("double"); }
          return;
        }
        if ((!t || t.state === "betting") && (!seat || seat.bet === 0)) {
          if (k === "e" || k === " " || k === "spacebar" || k === "enter") { stop(); placeSharedBet(); return; }
          if (typing) return; // let the bet input handle its own arrows/typing
          if (k === "arrowup" || k === "+" || k === "=") return bump(step);
          if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        }
        return;
      }

      // Blackjack: while a hand is live, H hit / S stand / D double / P split / I insure
      // (bet is committed). Pre-deal it's the usual deal + bet sizing.
      if (screen === "blackjack") {
        if (bj) {
          if (k === "h") { stop(); if (!dealing) void bjAct("hit"); }
          else if (k === "s") { stop(); if (!dealing) void bjAct("stand"); }
          else if (k === "d" && bj.can_double) { stop(); if (!dealing) void bjAct("double"); }
          else if (k === "p" && bj.can_split) { stop(); if (!dealing) void bjAct("split"); }
          else if (k === "i" && bj.can_insure) { stop(); if (!dealing) void bjAct("insure"); }
          return;
        }
        if (k === "e" || k === " " || k === "spacebar" || k === "enter") return deal();
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        return;
      }

      // Video Poker: pre-deal (deal/bet/V-variant) → hold (1–5 toggle, deal to Draw)
      // → optional double-or-nothing (D double / C collect / 1–4 pick).
      if (screen === "videopoker") {
        if (!vp) {
          if (k === "e" || k === " " || k === "spacebar" || k === "enter") return deal();
          if (k === "arrowup" || k === "+" || k === "=") return bump(step);
          if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
          if (k === "v") { stop(); setVpVariant((cur) => VP_VARIANTS[(VP_VARIANTS.findIndex((x) => x.key === cur) + 1) % VP_VARIANTS.length].key); }
          return;
        }
        if (vp.phase === "double_offer") {
          if (k === "d") { stop(); if (!dealing) void vpDoubleAct("start"); }
          else if (k === "c") { stop(); if (!dealing) void vpDoubleAct("collect"); }
          return;
        }
        if (vp.phase === "double_pick") {
          if (k >= "1" && k <= "4") { stop(); if (!dealing) void vpDoubleAct("pick", parseInt(k, 10)); }
          else if (k === "c") { stop(); if (!dealing) void vpDoubleAct("collect"); }
          return;
        }
        if (!vp.drawn) {
          if (k >= "1" && k <= "5") { stop(); toggleVpHold(parseInt(k, 10) - 1); return; }
          if (k === "e" || k === " " || k === "spacebar" || k === "enter") { stop(); if (!dealing) void vpDrawHand(); }
        }
        return;
      }

      // Roulette: bet with ↑↓, then a letter/number places the bet AND spins.
      if (screen === "roulette") {
        if (rouletteSpinning) return;
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        const spec = ({ r: "red", b: "black", e: "even", o: "odd", l: "low", h: "high", g: "straight:0", "1": "dozen:1", "2": "dozen:2", "3": "dozen:3" } as Record<string, string>)[k];
        if (spec) { stop(); placeRoulette(spec); }
        return;
      }

      // High-Low is phase-driven: once a base card is down, ↑/H = higher, ↓/L = lower
      // (the bet is already committed, so arrows no longer resize it).
      if (screen === "highlow") {
        if (hlBase) {
          if (k === "arrowup" || k === "h") { stop(); if (!dealing) void guessHL("higher"); }
          else if (k === "arrowdown" || k === "l") { stop(); if (!dealing) void guessHL("lower"); }
          return;
        }
        if (k === "e" || k === " " || k === "spacebar" || k === "enter") return deal();
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        return;
      }

      // Craps is a real layout: a spot letter CHIPS UP that spot by the current
      // bet (stacking if you press it again), Shift+letter takes it back down,
      // C clears the table and E/Space rolls everything at once. ↑↓ size the
      // chip. Note the arrows are checked before the spot letters so Shift+↑↓
      // still means "×10 bet", not "clear a spot".
      if (screen === "craps") {
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        if (k === "e" || k === " " || k === "spacebar" || k === "enter") { stop(); if (!dealing) void rollCraps(); return; }
        if (k === "c") { stop(); clearCrapsBets(); return; }
        const spot = ({ u: "under", o: "over", s: "seven", "7": "seven", f: "field", a: "anycraps", y: "yo", n: "snake", x: "boxcars" } as Record<string, string>)[k];
        if (spot) { stop(); if (!dealing) (e.shiftKey ? clearCrapsSpot : placeCrapsBet)(spot); }
        return;
      }

      // Mines: pre-deal it's bet + mine count; with a live board the arrows/WASD
      // steer the cursor tile, E reveals it, C cashes out.
      if (screen === "mines") {
        if (mn) {
          const move = (dr: number, dc: number) => {
            stop();
            setMnCursor((cur) => {
              const r = Math.floor(cur / 5) + dr, c = (cur % 5) + dc;
              const next = r * 5 + c;
              if (r < 0 || c < 0 || c > 4 || next > 23) return cur;
              sceneRef.current?.setMinesCursor(next);
              return next;
            });
          };
          if (k === "arrowup" || k === "w") return move(-1, 0);
          if (k === "arrowdown" || k === "s") return move(1, 0);
          if (k === "arrowleft" || k === "a") return move(0, -1);
          if (k === "arrowright" || k === "d") return move(0, 1);
          if (k === "e" || k === " " || k === "spacebar" || k === "enter") { stop(); if (!dealing) void mnReveal(mnCursor); }
          else if (k === "c") { stop(); if (!dealing) void mnCashOut(); }
          return;
        }
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        if (k === "m") { stop(); setMnCount((cur) => MINES_COUNTS[(MINES_COUNTS.indexOf(cur) + 1) % MINES_COUNTS.length]); return; }
        if (k === "e" || k === " " || k === "spacebar" || k === "enter") { stop(); if (!dealing) void dealMines(); }
        return;
      }

      // Plinko: E / Space / Enter drops the ball; R (or 1/2/3) picks the risk level.
      if (screen === "plinko") {
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        if (k === "e" || k === " " || k === "spacebar" || k === "enter") { stop(); if (!dealing) void dropPlinkoBet(); return; }
        if (k === "r") { stop(); setPlinkoRisk((cur) => PLINKO_RISKS[(PLINKO_RISKS.findIndex((x) => x.key === cur) + 1) % PLINKO_RISKS.length].key); return; }
        if (k >= "1" && k <= "3") { stop(); setPlinkoRisk(PLINKO_RISKS[parseInt(k, 10) - 1].key); }
        return;
      }

      // Slots: E / Space / Enter pulls the handle.
      if (screen === "slots") {
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        if (k === "e" || k === " " || k === "spacebar" || k === "enter") { stop(); if (!dealing) void spinSlotsBet(); }
        return;
      }

      // Coin Flip: H heads / T tails calls it and tosses the coin.
      if (screen === "coinflip") {
        if (k === "arrowup" || k === "+" || k === "=") return bump(step);
        if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
        if (k === "h" || k === "t") { stop(); if (!dealing) void flipCoinBet(k === "h" ? "heads" : "tails"); }
        return;
      }

      // War / Baccarat: bet sizing is always live.
      if (k === "arrowup" || k === "+" || k === "=") return bump(step);
      if (k === "arrowdown" || k === "-" || k === "_") return bump(-step);
      if (screen === "baccarat") {
        // P/1 Player, B/2 Banker, T/3 Tie.
        const side = (k === "p" || k === "1") ? "player" : (k === "b" || k === "2") ? "banker" : (k === "t" || k === "3") ? "tie" : null;
        if (side) { stop(); if (!dealing) void dealTable(side); }
      } else {
        // War: E (matches the "E play" muscle memory) / Space / Enter deals.
        if (k === "e" || k === " " || k === "spacebar" || k === "enter") deal();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inWorld, active, dealing, tableBet, hlBase, bj, vp, vpHolds, vpVariant, plinkoRisk, mn, mnCursor, mnCount, rouletteSpinning, tables, crapsBets]);


  // Dev perf HUD: Shift+P toggles the FPS / draw-call overlay (persisted).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.shiftKey && e.key.toLowerCase() === "p") {
        setPerf((v) => {
          const next = !v;
          try { localStorage.setItem("ce-perf", next ? "1" : "0"); } catch { /* nicety */ }
          return next;
        });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const getRenderStats = useCallback(() => sceneRef.current?.getRenderStats() ?? null, []);

  // Keep the in-world leaderboard board fed with live standings (every 30s).
  useEffect(() => {
    let alive = true;
    const refresh = () =>
      getPlayerLeaderboard("currency")
        .then((r) => { if (alive) sceneRef.current?.setLeaderboard(r.leaderboard || []); })
        .catch(() => {});
    refresh();
    const t = window.setInterval(refresh, 30000);
    return () => { alive = false; window.clearInterval(t); };
  }, []);

  // Track the player's session net (current balance vs. balance on arrival) so
  // the flavor cashier can quip about how the night's going.
  useEffect(() => {
    let alive = true;
    const refresh = () => getProfile(String(session.userId)).then((p) => {
      if (!alive) return;
      if (startNetRef.current === null) startNetRef.current = p.currency;
      setNet(p.currency - (startNetRef.current ?? p.currency));
    }).catch(() => {});
    refresh();
    const t = window.setInterval(refresh, 20000);
    return () => { alive = false; window.clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Decay active vices and recompute the screen-FX intensity (~3 Hz).
  useEffect(() => {
    const t = window.setInterval(() => {
      const now = Date.now();
      setVices((prev) => {
        const live = prev.filter((v) => v.endsAt > now);
        const total = live.reduce((s, v) => s + v.item.fx, 0);
        setIntensity(Math.min(1, total));
        return live.length === prev.length ? prev : live;
      });
      forceTick((n) => (n + 1) % 1000000); // keep the HUD countdowns ticking
    }, 300);
    return () => window.clearInterval(t);
  }, []);

  // Poll substance state every 8 s (lightweight GET, checks OD/withdrawal/medbay).
  useEffect(() => {
    let alive = true;
    const poll = () =>
      getSubstanceState()
        .then((s) => {
          if (!alive) return;
          subStateRef.current = s;
          setSubState(s);
          // Medbay check
          const now = Date.now() / 1000;
          if (s.in_medbay_until > now && !inMedbay) {
            setInMedbay(true);
            sceneRef.current?.triggerOdFlash();
            playSound("lose");
          } else if (s.in_medbay_until <= now && inMedbay) {
            setInMedbay(false);
          }
          // Withdrawal check — trigger shake if any withdrawal active
          if (Object.values(s.withdrawal).some(Boolean))
            sceneRef.current?.triggerWithdrawalShake();
          // Pending chaos effect
          if (s.chaos_effect) {
            setChaosToast(s.chaos_effect);
            later(() => setChaosToast(""), 4500);
          }
          // Apply substance FX to the scene
          applySubstanceFxFromState(s);
        })
        .catch(() => {});
    poll();
    const t = window.setInterval(poll, 8000);
    return () => { alive = false; window.clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inMedbay]);

  // Keep reduceFx toggle synced to scene
  useEffect(() => {
    sceneRef.current?.setReduceSubstanceFx(reduceFx);
    localStorage.setItem(STORAGE_REDUCE_FX, reduceFx ? "1" : "0");
  }, [reduceFx]);

  // Push graphics-quality changes to the live scene + persist them.
  useEffect(() => {
    qualityRef.current = quality;
    sceneRef.current?.applyQuality(quality);
    try { localStorage.setItem(QUALITY_KEY, JSON.stringify(quality)); } catch { /* nicety */ }
  }, [quality]);

  // Apply a whole preset, or flip one knob (which marks the set as "custom").
  // Brightness + reduce-strobing are personal display/accessibility preferences,
  // not perf tiers, so they ride through preset changes instead of snapping back.
  // Tone mapping rides through too — it's a look preference, not a fidelity tier
  // (both curves cost exactly the same).
  const applyPreset = useCallback((p: QualityPreset) =>
    setQuality((q) => ({ ...presetQuality(p), brightnessPct: q.brightnessPct, reduceStrobing: q.reduceStrobing, toneMap: q.toneMap })), []);
  const toggleQuality = useCallback((key: keyof QualitySettings) => {
    setQuality((q) => ({ ...q, preset: "custom", [key]: !q[key] }));
  }, []);
  const setReflections = useCallback((level: ReflectionLevel) => {
    setQuality((q) => ({ ...q, preset: "custom", reflections: level }));
  }, []);
  // Look preference, same cost either way — doesn't mark the preset "custom".
  const setToneMap = useCallback((curve: ToneMapCurve) => {
    setQuality((q) => ({ ...q, toneMap: curve }));
  }, []);
  // Accessibility toggle — doesn't mark the preset "custom" (see brightness note).
  const toggleReduceStrobing = useCallback(() => {
    setQuality((q) => ({ ...q, reduceStrobing: !q.reduceStrobing }));
  }, []);
  const setBrightnessPct = useCallback((value: number) => {
    const pct = Math.max(BRIGHTNESS_PCT_RANGE.min, Math.min(BRIGHTNESS_PCT_RANGE.max, value));
    // Brightness alone doesn't make the set "custom" — it's a display tweak, not
    // a fidelity change — so the active preset label stays put.
    setQuality((q) => ({ ...q, brightnessPct: pct }));
  }, []);

  const changeWorldStyle = useCallback((next: WorldStyle) => {
    if (worldStyleRef.current === next) return;
    worldStyleRef.current = next;
    saveWorldStyle(next);
    setWorldStyleState(next);
    setRestyling(true);
    setSceneEpoch((n) => n + 1); // → tears down + rebuilds the scene
  }, []);

  function applySubstanceFxFromState(s: SubstanceStateResult) {
    if (!sceneRef.current) return;
    const now = Date.now() / 1000;
    // Find the highest-priority active substance FX
    let topFx: string | null = null;
    let topPriority = -1;
    const PRIORITY: Record<string, number> = {
      ascendant_all: 10, static_glitch: 9, double_vision: 8, blackout: 7,
      phantom_overlay: 6, chrome_tells: 5, slow_mo: 4, lucky_sevens_flash: 3,
      golden_drain: 2, saturate_bloom: 1, greyscale_tilt: 0, washed: 0,
    };
    for (const [id, data] of Object.entries(s.active)) {
      const sub = SUBSTANCE_BY_ID[id];
      if (!sub) continue;
      const inComedown = data.expires_at < now && data.comedown_until > now;
      const fx = inComedown
        ? sub.comedownEffects?.visionEffect
        : (data.expires_at > now ? sub.effects.visionEffect : null);
      if (fx) {
        const p = PRIORITY[fx] ?? 0;
        if (p > topPriority) { topFx = `sub-fx-${fx.replace(/_/g, "-")}`; topPriority = p; }
      }
    }
    // Alcohol buzz overlay
    if (s.buzz > 0.3 && !topFx) topFx = "sub-fx-buzz";
    // Withdrawal shake is triggered separately; just apply a grey tint here
    if (Object.values(s.withdrawal).some(Boolean) && !topFx) topFx = "sub-fx-washed";
    sceneRef.current.applySubstanceFx(topFx);
  }

  // Nightclub audio — auto-advances through playlist when in the club
  useEffect(() => {
    const track = PLAYLIST[trackIdx % PLAYLIST.length];
    if (!track) return;
    const audio = new Audio(track.src);
    audio.volume = 0.55;
    audioRef.current = audio;
    audio.onended = () => setTrackIdx((i) => (i + 1) % PLAYLIST.length);
    // Audio only plays when player is in the nightclub (managed by onRoomChange)
    return () => { audio.pause(); audio.src = ""; };
  }, [trackIdx]);

  // Sync BPM to scene when track changes
  useEffect(() => {
    sceneRef.current?.setNightclubBpm(PLAYLIST[trackIdx % PLAYLIST.length]?.bpm ?? 128);
  }, [trackIdx]);

  async function buyDrink(item: ViceItem) {
    if (buying) return;
    setBuying(item.id);
    setSubErr("");
    try {
      const res = await buyVice(item.id);
      if (!res.success) { setSubErr(res.reason || "Couldn't buy that."); return; }
      playSound("click");
      const dur = (res.duration ?? item.durationSec) * 1000;
      setVices((prev) => [...prev, { uid: ++viceUid, item, endsAt: Date.now() + dur }]);
      sceneRef.current?.playVice(item.kind);
      setSubMenu(null);
    } catch {
      setSubErr("Network error.");
    } finally {
      setBuying(null);
    }
  }

  // Use a bathroom fixture: the scene runs the avatar lock + animation; we just
  // fire the matching SFX (timed to the activity length).
  function useBathroom(kind: BathroomNear) {
    const s = sceneRef.current;
    if (!s) return;
    if (kind === "stall") {
      if (!s.useStall()) return;
      playSound("fart");
      later(() => playSound("fart"), 1300);
      later(() => playSound("fart"), 2400);
      later(() => playSound("flush"), 3000);
    } else if (kind === "sink") {
      if (s.washHands()) playSound("water");
    } else if (kind === "dryer") {
      if (s.useDryer()) playSound("dryer");
    } else if (kind === "towel") {
      if (s.grabTowel()) { playSound("crumple"); setTossing(true); } // scene takes over aim/power/throw
    }
  }

  // Credit the first-shot reward (server validates + rate-limits).
  async function awardTossPrize() {
    try {
      const res = await tossTrashPrize();
      setNotice(res.success ? `🎯 Swish! +${(res.awarded ?? 25).toLocaleString()} Bucks!` : (res.reason || "🎯 Swish — nothing but net!"));
    } catch {
      setNotice("🎯 Swish — nothing but net!");
    }
    later(() => setNotice(""), 3000);
  }

  // Pull a fire-alarm station: the server applies the 500-Buck fine (may go
  // negative), then we kick off the 20s strobe + siren show client-side.
  async function pullAlarm() {
    if (pulling) return;
    setPulling(true);
    try {
      const res = await pullFireAlarm();
      if (!res.success) {
        setConfirmAlarm(false);
        setNotice(res.reason || "Couldn't pull the alarm.");
        later(() => setNotice(""), 2400);
        return;
      }
      setConfirmAlarm(false);
      setNotice(`🚨 Fire alarm pulled — fined ${(res.fine ?? 500).toLocaleString()} Bucks!`);
      later(() => setNotice(""), 4000);
      // Strobes (3D, in the scene) + horn/voice-evac audio + red screen flash for
      // 20s. triggerAlarm() also flags the zone as ours so it's broadcast to other
      // players, whose clients mirror the same show via onRemoteAlarm.
      const zone = sceneRef.current?.triggerAlarm() ?? "casino";
      runAlarmFx(zone);
    } catch {
      setNotice("Network error.");
      later(() => setNotice(""), 2400);
    } finally {
      setPulling(false);
    }
  }


  async function purchaseSubstance(itemId: string) {
    if (buying) return;
    setBuying(itemId);
    setSubErr("");
    try {
      const res = await buySubstance(itemId);
      if (!res.success) { setSubErr(res.reason || "Couldn't buy that."); return; }
      playSound("click");
      sceneRef.current?.playVice("drug");
      // Show chaos toast if mixing fired
      if (res.chaos_effect) {
        setChaosToast(res.chaos_effect);
        later(() => setChaosToast(""), 4500);
      }
      // OD triggered
      if (res.od_triggered) {
        sceneRef.current?.triggerOdFlash();
        setSubMenu(null);
        setInMedbay(true);
        playSound("lose");
        setNotice(`💀 OVERDOSE — Lost ${(res.od_chip_loss ?? 0).toLocaleString()} Bucks. Wake up in the medbay.`);
        later(() => setNotice(""), 4000);
      }
      // Refresh substance state immediately after purchase
      getSubstanceState().then((s) => {
        subStateRef.current = s;
        setSubState(s);
        applySubstanceFxFromState(s);
      }).catch(() => {});
      setSubMenu(null);
    } catch {
      setSubErr("Network error.");
    } finally {
      setBuying(null);
    }
  }

  async function purchaseBuzzDrink(itemId: string) {
    if (buying) return;
    setBuying(itemId);
    setSubErr("");
    try {
      const res = await buyBuzzDrink(itemId);
      if (!res.success) { setSubErr(res.reason || "Couldn't buy that."); return; }
      playSound("click");
      sceneRef.current?.playVice("drink");
      if (res.od_triggered) {
        setNotice("💀 BLACKOUT — woke up at the bar missing some chips.");
        later(() => setNotice(""), 3500);
      }
      getSubstanceState().then((s) => { subStateRef.current = s; setSubState(s); applySubstanceFxFromState(s); }).catch(() => {});
      setSubMenu(null);
    } catch {
      setSubErr("Network error.");
    } finally {
      setBuying(null);
    }
  }

  async function purchaseSafetyItem(itemId: string) {
    if (buying) return;
    setBuying(itemId);
    setSubErr("");
    try {
      const res = await useSubstanceItem(itemId);
      if (!res.success) { setSubErr(res.reason || "Couldn't use that."); return; }
      playSound("click");
      if (res.detox_cleared) setNotice("💊 Detox complete — slate wiped.");
      else if (res.antidote_added) setNotice("🧪 Antidote ready — you're shielded from the next OD.");
      else if (res.buzz_cleared) setNotice("🍔 Grease soaked — buzz meter halved.");
      later(() => setNotice(""), 3000);
      getSubstanceState().then((s) => { subStateRef.current = s; setSubState(s); sceneRef.current?.applySubstanceFx(null); }).catch(() => {});
      setSubMenu(null);
    } catch {
      setSubErr("Network error.");
    } finally {
      setBuying(null);
    }
  }

  function pickDance(id: string) {
    const next = currentDance === id ? null : id;
    setCurrentDance(next);
    sceneRef.current?.setDance(next);
  }

  async function enter(s: Station) {
    if (s.adminOnly) {
      const who = await adminWhoami().catch(() => ({ is_admin: false }));
      if (!who.is_admin) {
        playSound("lose");
        setNotice("🔒 Authorized personnel only.");
        later(() => setNotice(""), 2200);
        return;
      }
    }
    // Nightclub DJ booth → open dance picker
    if (s.id === "nightclub_dj") {
      setShowDancePick(true);
      return;
    }
    if (s.shared) {
      // Shared multiplayer table — take a seat in the server-run room over the
      // floor WS instead of the solo REST flow. The table view arrives with
      // every snapshot; the HUD + felt render entirely from it.
      playSound("click");
      setInWorld(s);
      setTableMsg("");
      sendFloorMsg({ type: "table_sit", table: s.id });
      sceneRef.current?.setPlayingStation(s.id); // lock movement + broadcast the seat
      sceneRef.current?.focusTable(s.x, s.z, s.floor ?? 0, 1, s.ry ?? 0);
      return;
    }
    if (s.inWorld) {
      // Immersive in-world version — play at the table, not the 2D overlay.
      playSound("click");
      setInWorld(s);
      setTableMsg("");
      setHlBase(null);
      setBj(null);
      setVp(null);
      setMn(null);
      setRouletteSpinning(false);
      sceneRef.current?.setPlayingStation(s.id); // lock movement at the table
      if (s.screen === "slots" || s.screen === "plinko") {
        // Upright cabinet/pegboard: front-on over-the-shoulder camera, not the felt
        // view. The Plinko board is taller, so it frames from a step further back.
        sceneRef.current?.focusSlot(s.x, s.z, s.floor ?? 0, s.ry ?? 0, s.screen === "plinko" ? 0.68 : 0.5);
      } else {
        // Overhead view of the felt, aligned to the table's facing so card rows /
        // boards run along the felt's long axis. Video Poker + Mines zoom in a
        // touch (shrunken cards / compact grid).
        sceneRef.current?.focusTable(s.x, s.z, s.floor ?? 0, s.screen === "videopoker" || s.screen === "mines" ? 0.8 : 1, s.ry ?? 0);
      }
      return;
    }
    playSound("click");
    setActive(s);
    sceneRef.current?.setPlayingStation(s.id);
  }

  // Play one hand at the current in-world table. War ignores `side`; Baccarat uses
  // it (player/banker/tie). Same server endpoints, rules and payouts as the 2D games —
  // this only changes the presentation (real 3D cards dealt on the felt).
  // Lay a Blackjack hand on the felt: dealer far, player near (or two split hands).
  // The dealer's hidden hole card ({rank:"?"}) renders as a face-down back.
  function leaveGame() {
    setActive(null);
    sceneRef.current?.setPlayingStation(null);
  }

  function changeLook(patch: Partial<AvatarLook>) {
    const next = normalizeLook({ ...lookRef.current, ...patch });
    lookRef.current = next;
    setLook(next);
    try { localStorage.setItem(LOOK_KEY, JSON.stringify(next)); } catch { /* nicety */ }
    sceneRef.current?.setLocalLook(next);
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "look", look: next }));
  }

  // ── Touch joystick ────────────────────────────────────────────────────
  const joyRef = useRef<HTMLDivElement>(null);
  const [thumb, setThumb] = useState({ x: 0, y: 0 });
  const joyId = useRef<number | null>(null);
  function joyMove(e: React.PointerEvent) {
    if (joyId.current !== e.pointerId || !joyRef.current) return;
    const r = joyRef.current.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    let dx = (e.clientX - cx) / (r.width / 2);
    let dy = (e.clientY - cy) / (r.height / 2);
    const m = Math.hypot(dx, dy);
    if (m > 1) { dx /= m; dy /= m; }
    setThumb({ x: dx, y: dy });
    sceneRef.current?.setJoystick(dx, dy);
  }
  function joyEnd(e: React.PointerEvent) {
    if (joyId.current !== e.pointerId) return;
    joyId.current = null;
    setThumb({ x: 0, y: 0 });
    sceneRef.current?.setJoystick(0, 0);
  }

  const GameComp = active ? GAME_COMPONENTS[active.screen] : null;

  return (
    <div className="ce-root">
      <div
        ref={containerRef}
        className={`ce-canvas${intensity > 0.02 ? " tipsy" : ""}`}
        style={intensity > 0.02 ? ({ "--tipsy": intensity.toFixed(3) } as React.CSSProperties) : undefined}
      />
      {intensity > 0.02 && (
        <div className="ce-fx" style={{ "--tipsy": intensity.toFixed(3) } as React.CSSProperties} />
      )}

      {perf && <PerfOverlay getStats={getRenderStats} />}

      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}

      <header className="ce-topbar">
        <button onClick={() => setConfirmExit(true)}>← Lobby</button>
        <span className="ce-title">🎲 Casino Experience <span className="ce-beta">BETA</span></span>
        <span className="ce-count">🏢 {floor === 3 ? "Rooftop" : `Floor ${floor + 1}`} · 👥 {count}</span>
      </header>

      {/* Shared multiplayer blackjack — the HUD renders entirely from the server's
          table view (betting window / turn order / per-seat hands / results). */}
      <FeltHud g={games} active={active} youRef={youRef} sceneRef={sceneRef} />

      {/* Corner spinner while the scene warms shaders / streams textures in the
          background (the honest "still loading" window for hitches). */}
      {sceneBusy && (
        <div className="ce-busy" title="Loading world in the background…">
          <span className="ce-busy-spin" /> loading
        </div>
      )}

      {/* Proximity chat: fading log strip + (when open) the input row. Visible
          in-world too so table players still see nearby conversation. */}
      {!active && (chatLog.length > 0 || chatOpen) && (
        <div className="ce-chat">
          <div className="ce-chatlog">
            {chatLog.map((l) => (
              <div key={l.id} className="ce-chatline"><b>{l.name}</b> {l.text}</div>
            ))}
          </div>
          {chatOpen && (
            <input
              className="ce-chatinput"
              autoFocus
              maxLength={120}
              placeholder="Say something… (Enter sends · Esc closes)"
              value={chatDraft}
              onChange={(e) => setChatDraft(e.target.value)}
              onKeyDown={(e) => {
                e.stopPropagation(); // keep keystrokes out of the movement/game handlers
                if (e.key === "Enter") sendChatDraft(chatDraft);
                else if (e.key === "Escape") { setChatOpen(false); setChatDraft(""); }
              }}
              onBlur={() => setChatOpen(false)}
            />
          )}
        </div>
      )}

      {!active && !inWorld && (
        <>
          <div className="ce-controls-hint">WASD walk · <b>Shift</b> sprint · <b>Space</b> jump · <b>E</b> play · <b>T</b> chat · <b>M</b> map · <b>F</b> grab door{inStripClub && <> · <b>C</b> strip/dress</>}</div>

          {showMap && (
            <Minimap
              getPose={() => sceneRef.current?.getLocalPose() ?? null}
              getPlayers={() => playersRef.current}
            />
          )}

          {/* Touch joystick (bottom-left) */}
          <div
            ref={joyRef}
            className="ce-joystick"
            onPointerDown={(e) => { joyId.current = e.pointerId; (e.target as HTMLElement).setPointerCapture(e.pointerId); joyMove(e); }}
            onPointerMove={joyMove}
            onPointerUp={joyEnd}
            onPointerCancel={joyEnd}
          >
            <div className="ce-joystick-thumb" style={{ transform: `translate(${thumb.x * 28}px, ${thumb.y * 28}px)` }} />
          </div>

          {/* Enter prompt */}
          {near && (
            <button className="ce-prompt" onClick={() => enter(near)}>
              <span className="ce-prompt-emoji">{near.emoji}</span>
              {near.verb ?? (near.multiplayer ? "Join" : "Play")} {near.label}
              {occ > 0 && <span className="ce-prompt-count">👥 {occ}</span>}
              <span className="ce-prompt-key">E</span>
            </button>
          )}

          <KartHud
            near={near}
            nearKart={nearKart}
            nearKartDesk={nearKartDesk}
            kartHud={kartHud}
            race={race}
            raceLaps={raceLaps}
            cycleRaceLaps={cycleRaceLaps}
            sceneRef={sceneRef}
            sendFloorMsg={sendFloorMsg}
            youRef={youRef}
          />

          {/* Bar / dealer prompt (only when not already standing at a machine) */}
          {nearVice && !near && (
            <button
              className="ce-prompt ce-vice-prompt"
              onClick={() => nearVice === "bar" ? setSubMenu("bar_buzz") : setSubMenu("dealer_sub")}
            >
              <span className="ce-prompt-emoji">{nearVice === "bar" ? "🍺" : "🧥"}</span>
              {nearVice === "bar" ? "Order a drink" : "See the dealer"}
              <span className="ce-prompt-key">E</span>
            </button>
          )}

          {/* Male stripper — player-initiated dance request (he never approaches) */}
          {nearStripper && !near && !nearVice && !stripperOffer && (
            <button className="ce-prompt ce-stripper-prompt" onClick={() => sceneRef.current?.requestStripperDance()}>
              <span className="ce-prompt-emoji">🔥</span>
              Ask for a dance
              <span className="ce-prompt-key">E</span>
            </button>
          )}

          {/* Roaming stripper — engage her, then sit on a bench/chair for the lap dance */}
          {nearRoamer && !near && !nearVice && !nearStripper && !stripperOffer && (
            <button className="ce-prompt ce-stripper-prompt" onClick={() => sceneRef.current?.engageRoamer()}>
              <span className="ce-prompt-emoji">💋</span>
              Get a dance
              <span className="ce-prompt-key">E</span>
            </button>
          )}

          {/* Fire-alarm pull-station prompt (lowest priority — only at a wall, away
              from machines and vendors) */}
          {nearAlarm && !near && !nearVice && !nearStripper && (
            <button className="ce-prompt ce-alarm-prompt" onClick={() => setConfirmAlarm(true)}>
              <span className="ce-prompt-emoji">🚨</span>
              Pull the fire alarm
              <span className="ce-prompt-key">E</span>
            </button>
          )}

          {/* Elevator — call button at a landing, or floor selector while riding */}
          {elevator && !near && (
            elevator.mode === "call" ? (
              <button className="ce-prompt ce-elev-call" onClick={() => sceneRef.current?.elevatorCall()}>
                <span className="ce-prompt-emoji">🛗</span>
                Call Elevator
                <span className="ce-prompt-key">E</span>
              </button>
            ) : (
              <div className="ce-elev-panel">
                <span className="ce-elev-title">
                  🛗 {elevator.moving ? `Going to ${elevator.dest === 3 ? "Rooftop" : `Floor ${elevator.dest + 1}`}…` : "Select Floor — press 1–4"}
                </span>
                <div className="ce-elev-floors">
                  {elevator.floors.map((f) => {
                    const isCur = f === elevator.current && !elevator.moving;
                    const isSel = f === elevator.dest && f !== elevator.current;
                    return (
                      <button
                        key={f}
                        className={`ce-elev-btn${isCur ? " cur" : ""}${isSel ? " sel" : ""}`}
                        disabled={isCur || elevator.moving}
                        onClick={() => sceneRef.current?.elevatorSelect(f)}
                      >
                        {f === 3 ? "R" : f + 1}
                      </button>
                    );
                  })}
                </div>
              </div>
            )
          )}

          {/* Sit / Stand on lounge seating */}
          {sitting ? (
            <button className="ce-prompt ce-seat-prompt" onClick={() => sceneRef.current?.stand()}>
              <span className="ce-prompt-emoji">🧍</span>
              Stand up
              <span className="ce-prompt-key">E</span>
            </button>
          ) : nearSeat && !near && !nearVice && !nearAlarm && !elevator && (
            <button className="ce-prompt ce-seat-prompt" onClick={() => sceneRef.current?.sit()}>
              <span className="ce-prompt-emoji">🪑</span>
              Sit down
              <span className="ce-prompt-key">E</span>
            </button>
          )}

          {/* Bathroom fixture prompts (lowest priority — only when not at anything else) */}
          {nearBathroom && !sitting && !near && !nearVice && !nearAlarm && !elevator && !nearSeat && (
            <button className="ce-prompt ce-bath-prompt" onClick={() => useBathroom(nearBathroom)}>
              <span className="ce-prompt-emoji">
                {nearBathroom === "stall" ? "🚽" : nearBathroom === "sink" ? "🚰" : nearBathroom === "dryer" ? "💨" : "🧻"}
              </span>
              {nearBathroom === "stall" ? "Use the stall"
                : nearBathroom === "sink" ? "Wash your hands"
                : nearBathroom === "dryer" ? "Dry your hands"
                : "Grab a paper towel"}
              <span className="ce-prompt-key">E</span>
            </button>
          )}

          {/* Paper-towel toss: the scene shows a live aim arc; this is the hint. */}
          {tossing && (
            <div className="ce-toss-hintbar">
              🧻 <b>Move the mouse</b> to aim · <b>scroll</b> for power · <b>click</b> to throw
              <span className="ce-toss-cancel">(walk away to cancel)</span>
            </div>
          )}
          {tossResult && (
            <div className={`ce-toss-result ${tossResult}`}>
              {tossResult === "swish" ? "🎯 Swish!" : "🗑️ So close!"}
            </div>
          )}

          {/* Active drink/drug effects (legacy) + substance chips */}
          <div className="ce-vice-hud">
            {vices.map((v) => (
              <div key={v.uid} className="ce-vice-chip" title={`${v.item.name} · luck +${v.item.luckPct}%`}>
                <span className="ce-vice-emoji">{v.item.emoji}</span>
                <span className="ce-vice-time">{Math.max(0, Math.ceil((v.endsAt - Date.now()) / 1000))}s</span>
              </div>
            ))}
            {/* Active substances */}
            {subState && Object.entries(subState.active).map(([id, data]) => {
              const sub = SUBSTANCE_BY_ID[id];
              if (!sub) return null;
              const now = Date.now() / 1000;
              const inComedown = data.expires_at < now && data.comedown_until > now;
              const remaining = Math.max(0, inComedown ? data.comedown_until - now : data.expires_at - now);
              if (remaining <= 0) return null;
              return (
                <div key={id} className={`ce-vice-chip sub-chip ${sub.chipClass}${inComedown ? " comedown" : ""}`}
                  title={`${sub.name} · ${inComedown ? "comedown" : "active"} · ${sub.shortDesc}`}>
                  <span className="ce-vice-emoji">{sub.emoji}</span>
                  <span className="ce-vice-time">{Math.ceil(remaining)}s{inComedown ? " ↓" : ""}</span>
                </div>
              );
            })}
            {/* Buzz meter */}
            {subState && subState.buzz > 0.05 && (
              <div className="ce-vice-chip sub-buzz-chip" title={`Buzz ${Math.round(subState.buzz * 100)}%`}>
                🍺 <span className="ce-buzz-bar"><span style={{ width: `${subState.buzz * 100}%` }} /></span>
              </div>
            )}
          </div>

          {/* Heat meter — shows when heat > 20% */}
          {subState && subState.heat > 0.20 && (
            <div className={`ce-heat-meter${subState.heat > 0.8 ? " hot" : ""}`} title="Heat — security is watching">
              🔥 <span className="ce-heat-bar"><span style={{ width: `${subState.heat * 100}%` }} /></span>
              {subState.heat > 0.8 && <span className="ce-heat-warn">SECURITY ALERT</span>}
            </div>
          )}

          <div className="ce-actions">
            {showEmotes && (
              <div className="ce-emote-bar">
                {EMOTES.map((em) => (
                  <button
                    key={em.id}
                    className="ce-emote-btn"
                    title={em.name}
                    onClick={() => { sceneRef.current?.playEmote(em.id); setShowEmotes(false); playSound("click"); }}
                  >
                    {em.emoji}
                  </button>
                ))}
              </div>
            )}
            <button onClick={() => setShowEmotes((v) => !v)}>😄 Emote</button>
            <button onClick={() => setChatOpen(true)}>💬 Chat</button>
            <button onClick={toggleMap} title="Toggle minimap (M)">🗺️ Map</button>
            <button onClick={() => setShowCustomize(true)}>🎨 Avatar</button>
            <button onClick={() => setShowGraphics(true)} title="Graphics quality">⚙️ Graphics</button>
            <button onClick={() => setReduceFx((r) => !r)} title="Toggle substance visual effects">
              {reduceFx ? "👁️‍🗨️ FX Off" : "🌈 FX On"}
            </button>
            <InviteButton session={session} />
          </div>

          {error && <p className="ce-error">⚠️ {error}</p>}
          {notice && <div className="ce-notice">{notice}</div>}
          {nearCashier && net !== null && (
            <div className="ce-speech">💬 <b>Cashier:</b> {cashierQuip(net)}</div>
          )}
        </>
      )}

      {/* Avatar customizer */}
      {showCustomize && (
        <CustomizePanel look={look} onClose={() => setShowCustomize(false)} changeLook={changeLook} inStripClub={inStripClub} />
      )}

      {/* Graphics quality settings — presets + per-feature toggles, so weaker
          machines can drop the expensive passes instead of running crippled. */}
      {showGraphics && (
        <GraphicsPanel
          quality={quality}
          onClose={() => setShowGraphics(false)}
          applyPreset={applyPreset}
          toggleQuality={toggleQuality}
          setReflections={setReflections}
          setToneMap={setToneMap}
          toggleReduceStrobing={toggleReduceStrobing}
          setBrightnessPct={setBrightnessPct}
          worldStyle={worldStyle}
          setWorldStyle={changeWorldStyle}
          restyling={restyling}
        />
      )}
      {/* ── Substance menus ──────────────────────────────────────── */}

      {/* Bar buzz drinks */}
      <SubstanceMenus
        subMenu={subMenu}
        setSubMenu={setSubMenu}
        setSubErr={setSubErr}
        subErr={subErr}
        subState={subState}
        setSubState={setSubState}
        inMedbay={inMedbay}
        setInMedbay={setInMedbay}
        chaosToast={chaosToast}
        buying={buying}
        buyDrink={buyDrink}
        purchaseSubstance={purchaseSubstance}
        purchaseBuzzDrink={purchaseBuzzDrink}
        purchaseSafetyItem={purchaseSafetyItem}
        active={active}
      />

      {/* ── Dance picker card (shown when player presses E at the DJ booth) ── */}
      {showDancePick && (
        <div className="ce-dance-card-veil" onClick={() => setShowDancePick(false)}>
          <div className="ce-dance-card" onClick={(e) => e.stopPropagation()}>
            <h3>Pick Your Move</h3>
            <div className="ce-dance-grid">
              {DANCE_STYLES.map((d) => (
                <button
                  key={d.id}
                  className={`ce-dance-btn${currentDance === d.id ? " active" : ""}`}
                  onClick={() => { pickDance(d.id); setShowDancePick(false); }}
                >
                  <span>{d.emoji}</span>
                  <span>{d.label}</span>
                </button>
              ))}
              {currentDance && (
                <button className="ce-dance-btn stop" onClick={() => { pickDance(currentDance); setShowDancePick(false); }}>
                  <span>🚫</span><span>Stop</span>
                </button>
              )}
            </div>
            <button className="ce-dance-close" onClick={() => setShowDancePick(false)}>✕</button>
          </div>
        </div>
      )}

      {/* ── Now Playing strip (shown on the club-annex levels) ── */}
      {currentRoom?.startsWith("club") && (
        <div className="ce-now-playing-strip">
          <span className="ce-np-icon">🎵</span>
          <span className="ce-np-text">{PLAYLIST[trackIdx % PLAYLIST.length]?.title} — {PLAYLIST[trackIdx % PLAYLIST.length]?.artist}</span>
          <button onClick={() => setTrackIdx((i) => (i + 1) % PLAYLIST.length)}>⏭</button>
        </div>
      )}

      {/* ── Hidden audio element for nightclub background music ── */}
      <audio ref={audioRef} src={PLAYLIST[trackIdx % PLAYLIST.length]?.src} loop={false}
        onEnded={() => setTrackIdx((i) => (i + 1) % PLAYLIST.length)} />

      {/* Leave-the-casino confirmation — fired by the ← Lobby button or by
          walking into an exterior door. Only "Leave" drops the floor. */}
      {confirmExit && (
        <div className="ce-modal-veil" onClick={() => setConfirmExit(false)}>
          <div className="ce-confirm" onClick={(e) => e.stopPropagation()}>
            <h2>🚪 Leave the casino?</h2>
            <p>You'll head back to the main menu. Any progress in an open game is saved.</p>
            <div className="ce-confirm-row">
              <button className="ce-confirm-cancel" onClick={() => setConfirmExit(false)}>Stay <span className="ce-confirm-key">Esc</span></button>
              <button className="ce-confirm-leave" onClick={() => { playSound("click"); onBack(); }}>Leave <span className="ce-confirm-key">Enter</span></button>
            </div>
          </div>
        </div>
      )}

      {/* Pull-the-fire-alarm confirmation — it's a 500-Buck fine, so don't let a
          stray E press trigger it. */}
      {confirmAlarm && (
        <div className="ce-modal-veil" onClick={() => setConfirmAlarm(false)}>
          <div className="ce-confirm" onClick={(e) => e.stopPropagation()}>
            <h2>🚨 Pull the fire alarm?</h2>
            <p>Pulling a false alarm carries a <b>500 Bucks</b> fine — and it can take you into the negative. The strobes and siren will go off for 20 seconds.</p>
            <div className="ce-confirm-row">
              <button className="ce-confirm-cancel" onClick={() => setConfirmAlarm(false)}>Never mind <span className="ce-confirm-key">Esc</span></button>
              <button className="ce-confirm-leave" disabled={pulling} onClick={pullAlarm}>{pulling ? "…" : <>Pull it! <span className="ce-confirm-key">Enter</span></>}</button>
            </div>
          </div>
        </div>
      )}

      {/* Strip-club nudity toggle — any patron can strip down / dress up. */}
      {inStripClub && (
        <button
          className="ce-nude-toggle"
          onClick={() => { const next = !localNude; sceneRef.current?.setLocalNude(next); setLocalNude(next); playSound("click"); }}
        >
          {localNude ? "🙈 Put clothes on" : "🍑 Strip down"} <span className="ce-confirm-key">C</span>
        </button>
      )}

      {/* Stripper proposition — a small card (Y/N keys also work, mouselook stays locked).
          "spill" + "private3" are 3-option (the paid option is on the right / Y key). */}
      {stripperOffer && (
        <div className="ce-stripper-offer">
          <div className="ce-stripper-card">
            <span className="ce-stripper-line">
              {stripperOffer.kind === "lap" ? "💋 Want a lap dance, baby?"
                : stripperOffer.kind === "follow" ? "😏 Follow me to the back?"
                : stripperOffer.kind === "spill" ? "💦 How do you want to spill mess?"
                : stripperOffer.kind === "bj" ? "💦 Want me to make you spill mess?"
                : "🔥 What are you in the mood for?"}
            </span>
            {stripperOffer.kind === "spill" ? (
              <div className="ce-stripper-row">
                <button className="ce-stripper-no" disabled={!!buying} onClick={() => { playSound("click"); sceneRef.current?.chooseSpill("no"); setStripperOffer(null); }}>
                  No thanks <span className="ce-confirm-key">N</span>
                </button>
                <button className="ce-stripper-mid" disabled={!!buying} onClick={() => { playSound("click"); void chargeAndSpill("face"); }}>
                  Face 💦 <span className="ce-confirm-key">F</span>
                </button>
                <button className="ce-stripper-yes" disabled={!!buying} onClick={() => { playSound("click"); void chargeAndSpill("inside"); }}>
                  {buying === "spill_inside" ? "…" : <>Inside · 500 🔥 <span className="ce-confirm-key">Y</span></>}
                </button>
              </div>
            ) : stripperOffer.kind === "private3" ? (
              <div className="ce-stripper-row">
                <button className="ce-stripper-no" disabled={!!buying} onClick={() => { playSound("click"); sceneRef.current?.choosePrivateAct("no"); setStripperOffer(null); }}>
                  No thanks <span className="ce-confirm-key">N</span>
                </button>
                <button className="ce-stripper-mid" disabled={!!buying} onClick={() => { playSound("click"); sceneRef.current?.choosePrivateAct("nude"); setStripperOffer(null); }}>
                  Nude dance (free) 🍑 <span className="ce-confirm-key">F</span>
                </button>
                <button className="ce-stripper-yes" disabled={!!buying} onClick={() => { playSound("click"); void chargeAndHookup(); }}>
                  {buying === "hookup" ? "…" : <>Hook up · 500 🔥 <span className="ce-confirm-key">Y</span></>}
                </button>
              </div>
            ) : (
              <div className="ce-stripper-row">
                <button className="ce-stripper-no" onClick={() => { playSound("click"); sceneRef.current?.answerStripperOffer(false); setStripperOffer(null); }}>
                  No thanks <span className="ce-confirm-key">N</span>
                </button>
                <button className="ce-stripper-yes" onClick={() => { playSound("click"); sceneRef.current?.answerStripperOffer(true); setStripperOffer(null); }}>
                  {stripperOffer.kind === "lap" ? "Yes please 💋" : stripperOffer.kind === "bj" ? "Do it 💦" : "Lead the way 💕"} <span className="ce-confirm-key">Y</span>
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Crowd applause / tip meter during an open-floor show; bills rain when it's maxed. */}
      {actHype != null && (
        <div className="ce-hype">
          <div className="ce-hype-label">{actHype >= 0.99 ? "💵 THE CROWD GOES WILD! 💵" : "👏 Crowd Hype"}</div>
          <div className="ce-hype-bar"><div className="ce-hype-fill" style={{ width: `${Math.round(actHype * 100)}%` }} /></div>
          {actHype >= 0.99 && (
            <div className="ce-tip-rain" aria-hidden>
              {Array.from({ length: 12 }).map((_, i) => (
                <span key={i} style={{ left: `${i * 8.5}%`, animationDelay: `${(i % 5) * 0.16}s` }}>💵</span>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Warm heartbeat vignette pulse at the climax. */}
      {climaxPulse && <div className="ce-climax-pulse" aria-hidden />}

      {/* Sex-act controls: pick a position (if any) + Finish. */}
      {actControls && (
        <div className="ce-act-controls">
          {actControls.positions.map((p, i) => (
            <button
              key={p.id}
              className={"ce-act-pos" + (p.id === actControls.current ? " active" : "")}
              onClick={() => { playSound("click"); sceneRef.current?.setActPosition(p.id as "ride" | "reverse" | "doggy" | "seated" | "behind" | "knees"); }}
            >
              {p.label} <span className="ce-confirm-key">{i + 1}</span>
            </button>
          ))}
          <button className="ce-act-finish" onClick={() => { playSound("click"); sceneRef.current?.finishAct(); }}>
            Spill mess 💦 <span className="ce-confirm-key">F</span>
          </button>
        </div>
      )}

      {/* Private-room spectator panel: when sitting/standing in a private room (and not
          performing yourself), tip the performer + drop a canned comment. Indexes must
          match the server's _STRIP_SAY_LINES order. */}
      {inStripRoom !== null && !actControls && (
        <div className="ce-strip-spectate">
          <button className="ce-strip-tip" onClick={() => { playSound("click"); sendFloorMsg({ type: "strip_tip_room" }); }}>
            💵 Tip the performer (1,000)
          </button>
          <div className="ce-strip-says">
            {STRIP_SAY_LINES.map((line, i) => (
              <button key={i} className="ce-strip-say" onClick={() => { playSound("click"); sendFloorMsg({ type: "strip_say", line: i }); }}>
                {line}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Patron's-eye "spill mess" overlay — white drips run down the screen (~4s). */}
      {faceSpill && (
        <div className="ce-face-spill" aria-hidden>
          {Array.from({ length: 9 }).map((_, i) => (
            <span key={i} className="ce-drip" style={{ left: `${6 + i * 10.5}%`, animationDelay: `${(i % 4) * 0.18}s` }} />
          ))}
        </div>
      )}

      {/* Red strobe vignette + banner while the alarm is active (20s). */}
      {alarmOn && alarmAudible && (
        <div className="ce-alarm-fx">
          <div className="ce-alarm-banner">🚨 FIRE ALARM 🚨</div>
        </div>
      )}

      {/* Launched game overlay — floor stays connected underneath */}
      {GameComp && (
        <div className="ce-game-overlay">
          <GameComp session={session} onBack={leaveGame} />
        </div>
      )}
    </div>
  );
}

