import { useEffect, useState, lazy, Suspense } from "react";
import { setupDiscord, isStandaloneWeb, startGuestSession, type Session } from "./discord";
import { Splash } from "./components/Splash";
import { Home } from "./screens/Home";
import { BankView } from "./screens/BankView";
import { Profile } from "./screens/Profile";
import { Leaderboard } from "./screens/Leaderboard";
import { Admin } from "./screens/Admin";
import { About } from "./screens/About";
import { ServiceHealth } from "./screens/ServiceHealth";
import { GameControl } from "./screens/GameControl";
import { BugReport } from "./screens/BugReport";
import { GameStats } from "./screens/GameStats";
import { Music } from "./screens/Music";
import { MusicSearch } from "./screens/MusicSearch";
import { Help } from "./screens/Help";
import { Shop } from "./screens/Shop";
import { Lottery } from "./screens/Lottery";
import { Trivia } from "./games/trivia/Trivia";
import { CoinFlip } from "./games/coinflip/CoinFlip";
import { PokerRoom } from "./games/poker/PokerRoom";
import { XtremeHoldem } from "./games/xtreme/XtremeHoldem";
import { VideoPoker } from "./games/videopoker/VideoPoker";
import { Blackjack } from "./games/blackjack/Blackjack";
import { Slots } from "./games/slots/Slots";
import { HighLow } from "./games/highlow/HighLow";
import { HorseRace } from "./games/horserace/HorseRace";
import { War } from "./games/war/War";
import { Baccarat } from "./games/baccarat/Baccarat";
import { Roulette } from "./games/roulette/Roulette";
import { Keno } from "./games/keno/Keno";
import { Plinko } from "./games/plinko/Plinko";
import { Craps } from "./games/craps/Craps";
import { Scratch } from "./games/scratch/Scratch";
import { Mines } from "./games/mines/Mines";
import { Quests } from "./games/quests/Quests";
import { Pets } from "./games/pets/Pets";
import { Wavelength } from "./games/wavelength/Wavelength";
import { Wordle } from "./games/wordle/Wordle";
import { Rummy } from "./games/rummy/Rummy";
import { Cribbage } from "./games/cribbage/Cribbage";
import { Risk } from "./games/risk/Risk";
import { LiarsDice } from "./games/liarsdice/LiarsDice";
import { Battleship } from "./games/battleship/Battleship";
import { Apologies } from "./games/apologies/Apologies";
import { Derby } from "./games/derby/Derby";
import { PetTourney } from "./games/pettourney/PetTourney";
import { Tower } from "./games/tower/Tower";
import { Solitaire } from "./games/solitaire/Solitaire";
import { P2048 } from "./games/p2048/P2048";
import { Imposter } from "./games/imposter/Imposter";
import { Codenames } from "./games/codenames/Codenames";
import { CustomWheel } from "./games/custom_wheel/CustomWheel";
import { Gauntlet } from "./games/gauntlet/Gauntlet";
import { Wrestle } from "./games/wrestle/Wrestle";
import { PokerTourney } from "./games/pokertourney/PokerTourney";
import { Dogbowl } from "./games/dogbowl/Dogbowl";
import { ThemePicker } from "./components/ThemePicker";
import { SoundButton } from "./components/SoundButton";
import { FpsMeter } from "./components/FpsMeter";
import { WalletPill } from "./components/WalletPill";
import { GameHelpButton } from "./components/GameHelpButton";
import { UpdateToast } from "./components/UpdateToast";
import { ErrorScreen } from "./components/ErrorBoundary";
import { WebLanding } from "./components/WebLanding";
import { installGlobalClickSound } from "./sounds";
import { AiChat } from "./screens/AiChat";
import { Overwatch } from "./screens/Overwatch";
import { Fortnite } from "./screens/Fortnite";

// Heavy canvas / real-time games are code-split so their engine (and assets)
// only download when a player actually opens one — keeps the main bundle lean
// for the casino/party games most sessions play.
const DrivingSim = lazy(() => import("./games/driving/DrivingSim").then((m) => ({ default: m.DrivingSim })));
const Royale = lazy(() => import("./games/royale/Royale").then((m) => ({ default: m.Royale })));
const PropHunt = lazy(() => import("./games/prophunt/PropHunt").then((m) => ({ default: m.PropHunt })));
const MarbleRace = lazy(() => import("./games/marble/MarbleRace").then((m) => ({ default: m.MarbleRace })));
const Crossy = lazy(() => import("./games/crossy/Crossy").then((m) => ({ default: m.Crossy })));
const OrbitalGolf = lazy(() => import("./games/orbital_golf/OrbitalGolf").then((m) => ({ default: m.OrbitalGolf })));
const AimTrainer = lazy(() => import("./games/aimtrainer/AimTrainer").then((m) => ({ default: m.AimTrainer })));
const CasinoExperience = lazy(() => import("./games/casino_experience/CasinoExperience").then((m) => ({ default: m.CasinoExperience })));
const MovieTheater = lazy(() => import("./games/theater/MovieTheater").then((m) => ({ default: m.MovieTheater })));

function safeHref(): string {
  try {
    return window.location.href;
  } catch {
    return "(unavailable)";
  }
}

function GameLoading() {
  return (
    <div className="center" style={{ flexDirection: "column", gap: 12 }}>
      <div className="spinner" aria-hidden />
      <p className="muted">Loading…</p>
    </div>
  );
}

export type Screen =
  | "home" | "bank" | "driving" | "coinflip" | "poker" | "xtreme"
  | "videopoker" | "blackjack" | "slots" | "highlow" | "horserace"
  | "war" | "baccarat" | "roulette" | "keno" | "plinko" | "craps" | "scratch" | "mines" | "wavelength" | "wordle"
  | "rummy" | "cribbage" | "risk"
  | "liarsdice" | "battleship" | "derby" | "pettourney" | "tower" | "solitaire"
  | "p2048" | "imposter" | "codenames" | "gauntlet" | "pokertourney" | "crossy" | "aimtrainer" | "wrestle" | "royale" | "prophunt" | "marble"
  | "profile" | "leaderboard" | "quests" | "pets" | "admin" | "gamestats" | "music" | "help"
  | "shop" | "lottery" | "trivia" | "health" | "gamecontrol" | "bugreport" | "aichat" | "about"
  | "overwatch" | "overwatchquiz" | "fortnite" | "fortnitequiz" | "dogbowl" | "orbital_golf"
  | "casino_experience" | "musicsearch" | "theater" | "custom_wheel" | "apologies";

/** The only screens a signed-out guest may open (see startGuestSession): those
 * whose data comes from unauthenticated endpoints. Everything else needs an
 * identity to read a balance or move money, so it isn't offered on the Home grid
 * AND is refused here — a stale screen or a future deep link can't slip past. */
const GUEST_SCREENS = new Set<Screen>(["home", "about"]);

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [screen, setScreen] = useState<Screen>("home");
  // Keep the branded splash up for a beat even if auth is instant, so it
  // doesn't flash. `bootDone` flips once session is ready AND the min time
  // elapsed; `fading` runs the 0.45s fade-out before we unmount it.
  const [minElapsed, setMinElapsed] = useState(false);
  const [bootDone, setBootDone] = useState(false);
  // Opened at the public URL instead of launched from Discord. The SDK handshake
  // is impossible there (no frame_id), so we don't even attempt it — we show the
  // web sign-in page and wait for the visitor to choose. Read once: the answer
  // can't change without a navigation.
  const [standalone] = useState(isStandaloneWeb);

  // Boot attempt counter — bumping it re-runs the effect below, which is how the
  // error screen retries WITHOUT a page reload. That distinction is the whole
  // point: inside Discord it's the RPC handshake that fails after an in-place
  // reload, so reloading again just reproduces it. setupDiscord() shares one
  // in-flight boot and discards a failed one, so re-calling it is safe.
  const [bootAttempt, setBootAttempt] = useState(0);

  useEffect(() => {
    if (!standalone) {
      setError(null);
      setupDiscord().then(setSession).catch((e) => setError(String(e)));
    }
  }, [standalone, bootAttempt]);

  useEffect(() => {
    const removeClickSound = installGlobalClickSound();
    const t = setTimeout(() => setMinElapsed(true), 1300);
    return () => { clearTimeout(t); removeClickSound(); };
  }, []);

  const ready = !!session && minElapsed;
  useEffect(() => {
    if (!ready || bootDone) return;
    const t = setTimeout(() => setBootDone(true), 450); // matches splash fade
    return () => clearTimeout(t);
  }, [ready, bootDone]);

  return (
    <>
      {standalone && !session ? (
        <WebLanding onGuest={() => setSession(startGuestSession())} />
      ) : error ? (
        <ErrorScreen
          title="Couldn't start the arcade"
          message={error}
          onRetry={() => setBootAttempt((n) => n + 1)}
          retryLabel="Reconnect to Discord"
          details={`Boot failed during Discord sign-in.\nURL: ${safeHref()}`}
        />
      ) : !bootDone ? (
        <>
          {session && (
            <Suspense fallback={<GameLoading />}>
              {renderScreen(session, screen, setScreen)}
            </Suspense>
          )}
          <Splash fading={ready} />
        </>
      ) : (
        <Suspense fallback={<GameLoading />}>
          {renderScreen(session!, screen, setScreen)}
        </Suspense>
      )}
      {/* A guest has no wallet to show and no games to be helped with. */}
      {bootDone && session && !session.guest && <WalletPill session={session} screen={screen} />}
      {bootDone && session && !session.guest && <GameHelpButton screen={screen} />}
      {bootDone && session && !session.guest && <UpdateToast />}
      <FpsMeter />
      <SoundButton />
      <ThemePicker />
    </>
  );
}

function renderScreen(session: Session, screen: Screen, setScreen: (s: Screen) => void) {
  const back = () => setScreen("home");
  // A guest never reaches a screen it can't load: fall back to Home rather than
  // rendering something that would just 401 in a loop.
  if (session.guest && !GUEST_SCREENS.has(screen)) {
    return <Home session={session} onNavigate={setScreen} />;
  }
  switch (screen) {
    case "bank":
      return <BankView session={session} onBack={back} />;
    case "profile":
      return <Profile session={session} onBack={back} />;
    case "leaderboard":
      return <Leaderboard session={session} onBack={back} />;
    case "gamestats":
      return <GameStats session={session} onBack={back} />;
    case "music":
      return <Music session={session} onBack={back} />;
    case "musicsearch":
      return <MusicSearch session={session} onBack={back} />;
    case "help":
      return <Help onBack={back} />;
    case "shop":
      return <Shop session={session} onBack={back} />;
    case "lottery":
      return <Lottery session={session} onBack={back} />;
    case "trivia":
      return <Trivia session={session} onBack={back} />;
    case "admin":
      return <Admin session={session} onBack={back} />;
    case "health":
      return <ServiceHealth session={session} onBack={back} />;
    case "gamecontrol":
      return <GameControl session={session} onBack={back} />;
    case "bugreport":
      return <BugReport session={session} onBack={back} />;
    case "about":
      return <About session={session} onBack={back} />;
    case "aichat":
      return <AiChat session={session} onBack={back} />;
    case "overwatch":
      return <Overwatch session={session} onBack={back} mode="info" />;
    case "overwatchquiz":
      return <Overwatch session={session} onBack={back} mode="quiz" />;
    case "fortnite":
      return <Fortnite session={session} onBack={back} mode="info" />;
    case "fortnitequiz":
      return <Fortnite session={session} onBack={back} mode="quiz" />;
    case "driving":
      return <DrivingSim onBack={back} />;
    case "coinflip":
      return <CoinFlip session={session} onBack={back} />;
    case "poker":
      return <PokerRoom session={session} onBack={back} />;
    case "xtreme":
      return <XtremeHoldem session={session} onBack={back} />;
    case "videopoker":
      return <VideoPoker session={session} onBack={back} />;
    case "blackjack":
      return <Blackjack session={session} onBack={back} />;
    case "slots":
      return <Slots session={session} onBack={back} />;
    case "highlow":
      return <HighLow session={session} onBack={back} />;
    case "horserace":
      return <HorseRace session={session} onBack={back} />;
    case "war":
      return <War session={session} onBack={back} />;
    case "baccarat":
      return <Baccarat session={session} onBack={back} />;
    case "roulette":
      return <Roulette session={session} onBack={back} />;
    case "keno":
      return <Keno session={session} onBack={back} />;
    case "plinko":
      return <Plinko session={session} onBack={back} />;
    case "craps":
      return <Craps session={session} onBack={back} />;
    case "scratch":
      return <Scratch session={session} onBack={back} />;
    case "mines":
      return <Mines session={session} onBack={back} />;
    case "quests":
      return <Quests session={session} onBack={back} />;
    case "pets":
      return <Pets session={session} onBack={back} />;
    case "wavelength":
      return <Wavelength session={session} onBack={back} />;
    case "wordle":
      return <Wordle session={session} onBack={back} />;
    case "rummy":
      return <Rummy session={session} onBack={back} />;
    case "cribbage":
      return <Cribbage session={session} onBack={back} />;
    case "risk":
      return <Risk session={session} onBack={back} />;
    case "liarsdice":
      return <LiarsDice session={session} onBack={back} />;
    case "battleship":
      return <Battleship session={session} onBack={back} />;
    case "apologies":
      return <Apologies session={session} onBack={back} />;
    case "derby":
      return <Derby session={session} onBack={back} />;
    case "pettourney":
      return <PetTourney session={session} onBack={back} />;
    case "tower":
      return <Tower session={session} onBack={back} />;
    case "solitaire":
      return <Solitaire session={session} onBack={back} />;
    case "p2048":
      return <P2048 session={session} onBack={back} />;
    case "imposter":
      return <Imposter session={session} onBack={back} />;
    case "codenames":
      return <Codenames session={session} onBack={back} />;
    case "gauntlet":
      return <Gauntlet session={session} onBack={back} />;
    case "wrestle":
      return <Wrestle session={session} onBack={back} />;
    case "royale":
      return <Royale session={session} onBack={back} />;
    case "prophunt":
      return <PropHunt session={session} onBack={back} />;
    case "marble":
      return <MarbleRace session={session} onBack={back} />;
    case "pokertourney":
      return <PokerTourney session={session} onBack={back} />;
    case "crossy":
      return <Crossy session={session} onBack={back} />;
    case "dogbowl":
      return <Dogbowl session={session} onBack={back} />;
    case "orbital_golf":
      return <OrbitalGolf session={session} onBack={back} />;
    case "aimtrainer":
      return <AimTrainer session={session} onBack={back} />;
    case "casino_experience":
      return <CasinoExperience session={session} onBack={back} />;
    case "theater":
      return <MovieTheater session={session} onBack={back} />;
    case "custom_wheel":
      return <CustomWheel session={session} onBack={back} />;
    default:
      return <Home session={session} onNavigate={setScreen} />;
  }
}
