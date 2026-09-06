import type { Screen } from "../../App";

/** A playable station on the casino floor. Walking up to one and pressing Enter
 * launches the matching existing Activity game (`screen`) as an overlay. */
export interface Station {
  id: string;
  label: string;
  emoji: string;
  /** Existing Activity screen to open when the player interacts. */
  screen: Screen;
  /** World position on the floor plane. */
  x: number;
  z: number;
  /** Which building level the station sits on (0 = ground). Defaults to 0. */
  floor?: number;
  /** Explicit world Y (for elevated strip floors that aren't global floors, e.g. the
   *  Nugget's upper gambling floor). When set, proximity also gates on player height. */
  y?: number;
  /** Skip building a 3D prop — the decor already renders a cabinet/table here; this
   *  station only provides the playable interaction (keeps dense banks cheap). */
  noProp?: boolean;
  /** Optional cabinet/table facing (radians). */
  ry?: number;
  /** RoomSpec id this station belongs to (NPC / ambient grouping). */
  room?: string;
  /** Drives the procedural mesh + glow color. Gambling props use slot/table/
   *  wheel; the rest are "interactable" fixtures that still open a `screen`. */
  kind: "slot" | "table" | "wheel" | "kiosk" | "atm" | "desk" | "terminal" | "tv";
  /** Neon accent (hex) for the cabinet and the nearby floor glow. */
  color: number;
  /** Shared-table game: others can gather and you "Join" the same room. */
  multiplayer?: boolean;
  /** How many avatars can visibly stand/sit around this station. */
  seats?: number;
  /** Restricted to admins (back-office terminals/TV) — gated via adminWhoami(). */
  adminOnly?: boolean;
  /** Play an immersive 3D version at the table instead of the 2D overlay. */
  inWorld?: boolean;
  /** Server-run SHARED table: everyone seated plays ONE live round together
   *  over the floor WS (table_* messages) instead of the solo REST flow.
   *  Pair with inWorld (the shared hand renders on the felt). */
  shared?: boolean;
  /** Verb shown in the prompt instead of Play/Join (e.g. "Use", "View"). */
  verb?: string;
}

/** The Nugget's upper gambling-floor height (a strip-local elevation via platform,
 *  not a global floor). Shared with decor.ts + scene.ts. */
export const NUGGET_Y1 = 6.8;

/** Generate the Nugget casino's playable machines + tables across BOTH floors. The
 *  cabinets/tables themselves are drawn by decor.ts from this same list, so these
 *  are `noProp` (interaction only) — keeping ~110 machines playable yet cheap. */
function nuggetStations(): Station[] {
  const out: Station[] = [];
  const slots: [Screen, string, string, number][] = [
    ["slots", "Slots", "🎰", 0xffcf3a], ["videopoker", "Video Poker", "🃏", 0x2bd0ff],
    ["keno", "Keno", "🔢", 0x2bd66a], ["mines", "Mines", "💣", 0xff7a3b],
    ["scratch", "Scratch Cards", "🎫", 0xff5577], ["coinflip", "Coin Flip", "🪙", 0xffd24a],
    ["highlow", "High-Low", "🔼", 0x36c2ff], ["wordle", "Wordle", "🔤", 0x46e0c8],
  ];
  let si = 0, k = 0;
  for (const [y, rows] of [[0, [-122, -131, -140, -149, -158]], [NUGGET_Y1, [-132, -141, -150, -159, -168]]] as const) {
    for (const zc of rows) for (let i = 0; i < 5; i++) {
      const sx = 57 + i * 2.3;
      for (const [dz, ry] of [[-0.55, Math.PI], [0.55, 0]] as const) {
        const [screen, label, emoji, color] = slots[si++ % slots.length];
        out.push({ id: `nug_s${k++}`, label, emoji, screen, x: sx, z: zc + dz, y, ry, floor: 0, room: "nugget", kind: "slot", color, noProp: true });
      }
    }
  }
  const tables: [Screen, string, string, number][] = [
    ["blackjack", "Blackjack", "🂡", 0x2bd66a], ["baccarat", "Baccarat", "🎴", 0x8b5bff],
    ["poker", "Poker", "🃏", 0xffd24a], ["war", "War", "⚔️", 0xff5577],
  ];
  let ti = 0;
  for (const [y, zs] of [[0, [-114, -128, -142, -156, -170]], [NUGGET_Y1, [-126, -140, -154]]] as const) {
    for (const tz of zs) {
      const [screen, label, emoji, color] = tables[ti % tables.length];
      out.push({ id: `nug_t${ti++}_${Math.round(y)}`, label, emoji, screen, x: 75, z: tz, y, ry: Math.PI, floor: 0, room: "nugget", kind: "table", color, noProp: true });
    }
  }
  out.push({ id: "nug_roulette", label: "Roulette", emoji: "🎡", screen: "roulette", x: 56, z: -167, y: 0, ry: 0, floor: 0, room: "nugget", kind: "wheel", color: 0xff3b3b, noProp: true });
  // The Nugget's ground-floor blackjack table (nug_t0_0) is a SHARED multiplayer
  // table — the server runs one live round for everyone seated (see types.ts
  // TableView). Its id is wired into TABLE_STATION_IDS in cogs/activity_api.py.
  const nugBj = out.find((s) => s.id === "nug_t0_0");
  if (nugBj) Object.assign(nugBj, { label: "Blackjack (Live Table)", multiplayer: true, shared: true, inWorld: true, seats: 5 });
  return out;
}
export const NUGGET_STATIONS: Station[] = nuggetStations();

// The casino floor: classic machines + felt tables spread across the maze of
// rooms authored in layout.ts. Positions are tuned to the X[-44,44] Z[-36,36]
// building so nothing overlaps a wall or doorway.
export const STATIONS: Station[] = [
  // ── Main gaming hall ──
  { id: "poker", label: "Poker Table", emoji: "🃏", screen: "poker", x: 0, z: 0, room: "hall", kind: "table", color: 0xffd24a, multiplayer: true, seats: 6 },
  { id: "roulette", label: "Roulette", emoji: "🎡", screen: "roulette", x: 0, z: 17, room: "hall", kind: "wheel", color: 0xff3b3b, inWorld: true },
  { id: "xtreme", label: "Xtreme Hold'em", emoji: "♠️", screen: "xtreme", x: -13, z: -14, room: "hall", kind: "table", color: 0x46e0c8 },
  // West slot bank — the x=-20 row faces EAST (toward the hall centre); the x=-24
  // row behind it faces WEST, so the bank is back-to-back facing outward (no
  // machine staring at the back of another).
  { id: "slots", label: "Slots", emoji: "🎰", screen: "slots", x: -20, z: -12, ry: Math.PI / 2, room: "hall", kind: "slot", color: 0xff3b6b, inWorld: true },
  { id: "videopoker", label: "Video Poker", emoji: "🃏", screen: "videopoker", x: -20, z: 0, ry: Math.PI / 2, room: "hall", kind: "table", color: 0x36c2ff, inWorld: true },
  // Mines is a felt table — the in-world minefield grid is laid on the baize.
  { id: "mines", label: "Mines", emoji: "💣", screen: "mines", x: -20, z: 12, ry: Math.PI / 2, room: "hall", kind: "table", color: 0xffc83b, inWorld: true },
  // East column faces WEST toward the hall centre (was facing north into each other).
  { id: "plinko", label: "Plinko", emoji: "📍", screen: "plinko", x: 20, z: -12, ry: -Math.PI / 2, room: "hall", kind: "slot", color: 0x8b5bff, inWorld: true },
  { id: "craps", label: "Craps", emoji: "🎲", screen: "craps", x: 20, z: 14, room: "hall", kind: "table", color: 0xff7a3b, inWorld: true },

  // ── Upstairs: High-Stakes Poker (floor 2, via the atrium stairs/elevator) ──
  { id: "pokertourney", label: "Poker Tournament", emoji: "🏆", screen: "pokertourney", x: -36, z: 24, floor: 1, room: "west2", kind: "table", color: 0xffd24a },

  // ── High-limit salon (dim, behind a door) ──
  { id: "blackjack", label: "Blackjack", emoji: "🂡", screen: "blackjack", x: -36, z: 8, room: "salon", kind: "table", color: 0x2bd66a, inWorld: true },
  { id: "baccarat", label: "Baccarat", emoji: "🎴", screen: "baccarat", x: -36, z: -1, room: "salon", kind: "table", color: 0x8b5bff, inWorld: true },

  // ── Arcade (east) ──
  { id: "keno", label: "Keno", emoji: "🔢", screen: "keno", x: 34, z: 2, room: "arcade", kind: "slot", color: 0x2bd66a },
  { id: "scratch", label: "Scratch Cards", emoji: "🎫", screen: "scratch", x: 40, z: 2, room: "arcade", kind: "slot", color: 0xff7a3b },
  { id: "horserace", label: "Horse Race", emoji: "🐎", screen: "horserace", x: 37, z: 12, room: "arcade", kind: "wheel", color: 0xc8a14a },

  // ── Quick Play / sportsbook nook (southeast) ──
  // Coin Flip is a Two-Up-style felt table so the in-world coin lands on baize.
  { id: "coinflip", label: "Coin Flip", emoji: "🪙", screen: "coinflip", x: 34, z: -14, room: "sportsbook", kind: "table", color: 0xffd24a, inWorld: true },
  { id: "highlow", label: "High-Low", emoji: "🔼", screen: "highlow", x: 40, z: -14, room: "sportsbook", kind: "table", color: 0x36c2ff, inWorld: true },
  { id: "war", label: "War", emoji: "⚔️", screen: "war", x: 34, z: -24, room: "sportsbook", kind: "table", color: 0xff5577, inWorld: true },
  { id: "wordle", label: "Wordle", emoji: "🔤", screen: "wordle", x: 40, z: -24, room: "sportsbook", kind: "slot", color: 0x46e0c8 },

  // ── Cashier cage / ATM (entrance, east side) ──
  { id: "atm", label: "ATM — Bank", emoji: "🏧", screen: "bank", x: 26, z: -33, room: "entrance", kind: "atm", color: 0x2bd66a, verb: "Use" },
  // (The cashier is a flavor NPC, not a station — see the cashier cage in decor.ts.)
  { id: "giftshop", label: "Gift Shop", emoji: "🛍️", screen: "shop", x: 24, z: 30, ry: -Math.PI / 2, room: "bar", kind: "desk", color: 0xffd24a, verb: "Shop" },
  { id: "lotto_kiosk", label: "Lottery Kiosk", emoji: "🎟️", screen: "lottery", x: 8, z: -34, room: "entrance", kind: "kiosk", color: 0xff7a3b, verb: "Use" },
  { id: "courtyard_bank", label: "Bank Teller", emoji: "🏦", screen: "bank", x: -55, z: -115.3, ry: 0, room: "courtyard", kind: "atm", color: 0x2bd66a, verb: "Use" },
  { id: "petpark", label: "Pet Park", emoji: "🐾", screen: "pets", x: 30, z: -44, room: "courtyard", kind: "desk", color: 0x2bff7a, verb: "Visit" },
  // The Nugget casino (Vegas Blvd strip) — playable machines/tables on both floors
  // are appended below via nuggetStations() (their cabinets are drawn by decor.ts).

  // ── Back office (behind the STAFF ONLY door — admin gated) ──
  { id: "admin_terminal", label: "Admin Console", emoji: "🛠️", screen: "admin", x: -25, z: -34, room: "backoffice", kind: "terminal", color: 0xff3b3b, adminOnly: true, verb: "Access" },
  { id: "gamectl_terminal", label: "Game Control", emoji: "🎛️", screen: "gamecontrol", x: -21, z: -34, room: "backoffice", kind: "terminal", color: 0xff5577, adminOnly: true, verb: "Access" },
  { id: "stats_terminal", label: "Game Stats", emoji: "📊", screen: "gamestats", x: -17, z: -34, room: "backoffice", kind: "terminal", color: 0x36c2ff, adminOnly: true, verb: "View" },
  { id: "health_tv", label: "Service Health", emoji: "🩺", screen: "health", x: -27.6, z: -31, ry: Math.PI / 2, room: "backoffice", kind: "tv", color: 0x2bd66a, adminOnly: true, verb: "View" },

  // ── Sportsbook / info wall (bar lounge, north) ──
  // Info wall — a tidy row along z=24 all facing the hall (south, ry=π).
  { id: "ow_kiosk", label: "Overwatch Info", emoji: "🎮", screen: "overwatch", x: -18, z: 24, ry: Math.PI, room: "bar", kind: "kiosk", color: 0xff7a1a, verb: "Browse" },
  { id: "fn_kiosk", label: "Fortnite Info", emoji: "🛡️", screen: "fortnite", x: -12, z: 24, ry: Math.PI, room: "bar", kind: "kiosk", color: 0x8b5bff, verb: "Browse" },
  { id: "leaderboard_term", label: "Leaderboard", emoji: "🏅", screen: "leaderboard", x: -6, z: 24, ry: Math.PI, room: "bar", kind: "terminal", color: 0xffd24a, verb: "View" },
  { id: "profile_term", label: "My Profile", emoji: "🪪", screen: "profile", x: 0, z: 24, ry: Math.PI, room: "bar", kind: "terminal", color: 0x36c2ff, verb: "View" },
  { id: "quest_board", label: "Quest Board", emoji: "📜", screen: "quests", x: 6, z: 24, ry: Math.PI, room: "bar", kind: "kiosk", color: 0x2bd66a, verb: "View" },

  // ── DJ booth + song requests (bar lounge) ──
  { id: "dj_booth", label: "DJ Booth", emoji: "🎧", screen: "music", x: -20, z: 33, ry: Math.PI, room: "bar", kind: "terminal", color: 0xff3b8b, verb: "Open" },
  { id: "song_request", label: "Request a Song", emoji: "🎵", screen: "musicsearch", x: 14, z: 33, ry: Math.PI, room: "bar", kind: "kiosk", color: 0x8b5bff, verb: "Request" },

  // ── Concierge / guest services (entrance) ──
  { id: "concierge", label: "Concierge — Help", emoji: "🛎️", screen: "help", x: -8, z: -33, room: "entrance", kind: "desk", color: 0x36c2ff, verb: "Ask" },
  { id: "suggestion_box", label: "Report a Bug", emoji: "🐞", screen: "bugreport", x: -13, z: -34, room: "entrance", kind: "kiosk", color: 0xffc83b, verb: "Use" },
  { id: "ai_concierge", label: "AI Concierge", emoji: "🤖", screen: "aichat", x: 14, z: -34, room: "entrance", kind: "kiosk", color: 0x46e0c8, verb: "Chat" },

  // ── Arcade racing cabinet ──
  { id: "driving_cab", label: "Driving Sim", emoji: "🏎️", screen: "driving", x: 31, z: -3, room: "arcade", kind: "slot", color: 0xff7a3b, verb: "Play" },

  // ── Floor 2: Game Mezzanine (open) — card + strategy games ──
  { id: "rummy", label: "Rummy", emoji: "🃏", screen: "rummy", x: -18, z: -8, floor: 1, room: "mezz2", kind: "table", color: 0x2bd66a },
  { id: "cribbage", label: "Cribbage", emoji: "🂭", screen: "cribbage", x: -6, z: -8, floor: 1, room: "mezz2", kind: "table", color: 0xff7a3b },
  { id: "risk", label: "Risk", emoji: "🗺️", screen: "risk", x: 6, z: -8, floor: 1, room: "mezz2", kind: "table", color: 0xff5577 },
  { id: "battleship", label: "Battleship", emoji: "🚢", screen: "battleship", x: 18, z: -8, floor: 1, room: "mezz2", kind: "table", color: 0x36c2ff },
  { id: "liarsdice", label: "Liar's Dice", emoji: "🎲", screen: "liarsdice", x: 0, z: 9, floor: 1, room: "mezz2", kind: "table", color: 0xffd24a },

  // ── Floor 2: Sky Lounge party games ──
  { id: "wavelength", label: "Wavelength", emoji: "🌈", screen: "wavelength", x: -18, z: 28, floor: 1, room: "bar2", kind: "table", color: 0x46e0c8 },
  { id: "imposter", label: "Imposter", emoji: "🔪", screen: "imposter", x: -6, z: 28, floor: 1, room: "bar2", kind: "table", color: 0xff3b6b },
  { id: "codenames", label: "Codenames", emoji: "🕵️", screen: "codenames", x: 6, z: 28, floor: 1, room: "bar2", kind: "table", color: 0x8b5bff },
  { id: "gauntlet", label: "Gauntlet", emoji: "⚔️", screen: "gauntlet", x: 36, z: 6, floor: 1, room: "skyfloor", kind: "table", color: 0xffc83b },

  // ── Floor 2: Arcade Loft — basic arcade cabinets ──
  { id: "tower", label: "Tower", emoji: "🗼", screen: "tower", x: 34, z: -12, floor: 1, room: "arcade2", kind: "slot", color: 0x36c2ff },
  { id: "crossy", label: "Crossy Road", emoji: "🐔", screen: "crossy", x: 40, z: -12, floor: 1, room: "arcade2", kind: "slot", color: 0x2bd66a },
  { id: "aimtrainer", label: "Aim Trainer", emoji: "🎯", screen: "aimtrainer", x: 34, z: -24, floor: 1, room: "arcade2", kind: "slot", color: 0xff5577 },
  { id: "p2048", label: "2048", emoji: "🔢", screen: "p2048", x: 40, z: -24, floor: 1, room: "arcade2", kind: "slot", color: 0xffd24a },

  // ── Floor 2: Quiz Lounge — quizzes + trivia ──
  { id: "owquiz", label: "Overwatch Quiz", emoji: "🎮", screen: "overwatchquiz", x: -12, z: -30, floor: 1, room: "lounge2", kind: "kiosk", color: 0xff7a1a, verb: "Play" },
  { id: "fnquiz", label: "Fortnite Quiz", emoji: "🛡️", screen: "fortnitequiz", x: 0, z: -30, floor: 1, room: "lounge2", kind: "kiosk", color: 0x8b5bff, verb: "Play" },
  { id: "trivia", label: "Trivia", emoji: "❓", screen: "trivia", x: 12, z: -30, floor: 1, room: "lounge2", kind: "kiosk", color: 0x2bd66a, verb: "Play" },

  // ── Floor 2: Card & Casual (west) — solitaire + dog bowl ──
  { id: "solitaire", label: "Solitaire", emoji: "🃏", screen: "solitaire", x: -36, z: 10, floor: 1, room: "west2", kind: "table", color: 0x46e0c8 },
  { id: "dogbowl", label: "Dog Bowl", emoji: "🐶", screen: "dogbowl", x: -36, z: -20, floor: 1, room: "west2", kind: "table", color: 0xffc83b },

  // ── Entertainment Wing: The Arena (room id "nightclub" — wrestling ring) ──
  // DJ booth relocated to The Nugget's EAST atrium wall (booth prop lives in
  // decor.buildStrip's Nugget block; the west aisle is the grand staircase).
  { id: "nightclub_dj", label: "DJ Booth", emoji: "🎧", screen: "music", x: 77.9, z: -116.5, room: "nugget", kind: "terminal", color: 0xff00ff, verb: "Pick a dance", floor: 0, noProp: true },
  { id: "wrestle", label: "Wrestling Ring", emoji: "🤼", screen: "wrestle", x: 0, z: 53, room: "nightclub", kind: "desk", color: 0xff5577, verb: "Enter the ring" },
  { id: "royale", label: "Battle Royale", emoji: "🪂", screen: "royale", x: -9, z: 53, room: "nightclub", kind: "slot", color: 0x8b5bff, verb: "Play" },
  { id: "prophunt", label: "Prop Hunt", emoji: "📦", screen: "prophunt", x: 9, z: 53, room: "nightclub", kind: "slot", color: 0x2bd66a, verb: "Play" },
  { id: "marble", label: "Marble Race", emoji: "🏁", screen: "marble", x: 18, z: 53, room: "nightclub", kind: "table", color: 0xff7a3b, multiplayer: true, seats: 6, verb: "Race" },

  // ── Entertainment Wing: Orbital Golf ──
  { id: "orbital_golf", label: "Orbital Golf", emoji: "⛳", screen: "orbital_golf", x: 29, z: 53, room: "golf", kind: "desk", color: 0x8fe0ff, verb: "Tee off" },

  // ── Entertainment Wing: Pet Lounge ──
  { id: "pets", label: "Pets", emoji: "🐾", screen: "pets", x: -29, z: 53, room: "petlounge", kind: "desk", color: 0xffd24a, verb: "Visit" },
  { id: "pettourney", label: "Pet Tournament", emoji: "🏆", screen: "pettourney", x: -38, z: 53, room: "petlounge", kind: "table", color: 0xff7a3b },
  { id: "derby", label: "Derby", emoji: "🐎", screen: "derby", x: -20, z: 53, room: "petlounge", kind: "table", color: 0x2bd66a },

  // ── Extra machines/tables for popular games (banks + spread across areas) ──
  { id: "slots2", label: "Slots", emoji: "🎰", screen: "slots", x: -24, z: -12, room: "hall", kind: "slot", color: 0xff8c3b, inWorld: true },
  { id: "slots3", label: "Slots", emoji: "🎰", screen: "slots", x: -24, z: -7, room: "hall", kind: "slot", color: 0x3bd0ff, inWorld: true },
  { id: "slots4", label: "Slots", emoji: "🎰", screen: "slots", x: -20, z: -7, room: "hall", kind: "slot", color: 0xffd23b, inWorld: true },
  // Shared multiplayer blackjack — one live server-run round for everyone seated
  // (rides the floor WS; see TABLE_STATION_IDS in cogs/activity_api.py).
  { id: "blackjack2", label: "Blackjack (Live Table)", emoji: "🂡", screen: "blackjack", x: 20, z: 2, room: "hall", kind: "table", color: 0x2bd66a, inWorld: true, multiplayer: true, shared: true, seats: 5 },
  { id: "slots5", label: "Slots", emoji: "🎰", screen: "slots", x: 40, z: 4, floor: 1, room: "skyfloor", kind: "slot", color: 0x8b5bff, inWorld: true },
  { id: "slots6", label: "Slots", emoji: "🎰", screen: "slots", x: 36, z: 4, floor: 1, room: "skyfloor", kind: "slot", color: 0x2bff8b, inWorld: true },

  // ── Floor 3 (index 2): Sky Deck — open gaming at the stairs/lift arrival ──
  { id: "roulette2", label: "Roulette", emoji: "🎡", screen: "roulette", x: 34, z: 8, floor: 2, room: "obsdeck", kind: "wheel", color: 0xff3b3b, inWorld: true },
  { id: "slots7", label: "Slots", emoji: "🎰", screen: "slots", x: 40, z: 2, floor: 2, room: "obsdeck", kind: "slot", color: 0x36c2ff, inWorld: true },
  { id: "slots8", label: "Slots", emoji: "🎰", screen: "slots", x: 36, z: 2, floor: 2, room: "obsdeck", kind: "slot", color: 0xffd23b, inWorld: true },

  // ── Floor 3: Penthouse Floor (open mezzanine) — premium tables ──
  { id: "poker2", label: "Poker Table", emoji: "🃏", screen: "poker", x: -18, z: -8, floor: 2, room: "mezz3", kind: "table", color: 0xffd24a, multiplayer: true, seats: 6 },
  { id: "blackjack3", label: "Blackjack", emoji: "🂡", screen: "blackjack", x: -6, z: -8, floor: 2, room: "mezz3", kind: "table", color: 0x2bd66a, inWorld: true },
  { id: "baccarat2", label: "Baccarat", emoji: "🎴", screen: "baccarat", x: 6, z: -8, floor: 2, room: "mezz3", kind: "table", color: 0x8b5bff, inWorld: true },
  { id: "craps2", label: "Craps", emoji: "🎲", screen: "craps", x: 18, z: -8, floor: 2, room: "mezz3", kind: "table", color: 0xff7a3b, inWorld: true },
  { id: "videopoker2", label: "Video Poker", emoji: "🃏", screen: "videopoker", x: 0, z: 10, floor: 2, room: "mezz3", kind: "table", color: 0x36c2ff, inWorld: true },

  // ── Floor 3: Cigar Lounge (dim) — a quiet high-limit table ──
  { id: "blackjack4", label: "High-Limit Blackjack", emoji: "🂡", screen: "blackjack", x: 36, z: -20, floor: 2, room: "cigarlounge", kind: "table", color: 0xc89a3a, inWorld: true },

  // ── Floor 3: VIP Lounge (dim) — a private poker table ──
  { id: "poker3", label: "VIP Poker", emoji: "🃏", screen: "poker", x: 0, z: -30, floor: 2, room: "vipsuite", kind: "table", color: 0xffd24a, multiplayer: true, seats: 6 },

  // ── Floor 3: High-Limit Sky (dim) — roulette + slots ──
  { id: "roulette3", label: "High-Limit Roulette", emoji: "🎡", screen: "roulette", x: -36, z: 10, floor: 2, room: "highsky", kind: "wheel", color: 0xff3b3b, inWorld: true },
  { id: "slots9", label: "Slots", emoji: "🎰", screen: "slots", x: -36, z: -10, floor: 2, room: "highsky", kind: "slot", color: 0x8b5bff, inWorld: true },

  // ── Fill the sparse upper floors with extra machines/tables ──
  { id: "blackjack5", label: "Blackjack", emoji: "🂡", screen: "blackjack", x: -10, z: 16, floor: 1, room: "mezz2", kind: "table", color: 0x2bd66a, inWorld: true },
  { id: "roulette4", label: "Roulette", emoji: "🎡", screen: "roulette", x: 10, z: 16, floor: 1, room: "mezz2", kind: "wheel", color: 0xff3b3b, inWorld: true },
  { id: "baccarat3", label: "High-Limit Baccarat", emoji: "🎴", screen: "baccarat", x: -36, z: 0, floor: 1, room: "west2", kind: "table", color: 0x8b5bff, inWorld: true },
  { id: "slots12", label: "Slots", emoji: "🎰", screen: "slots", x: -40, z: -10, floor: 1, room: "west2", kind: "slot", color: 0xffc83b, inWorld: true },
  { id: "blackjack7", label: "Blackjack", emoji: "🂡", screen: "blackjack", x: -10, z: 16, floor: 2, room: "mezz3", kind: "table", color: 0x2bd66a, inWorld: true },
  { id: "keno2", label: "Keno", emoji: "🔢", screen: "keno", x: 10, z: 16, floor: 2, room: "mezz3", kind: "slot", color: 0x2bd66a },
  { id: "baccarat4", label: "High-Limit Baccarat", emoji: "🎴", screen: "baccarat", x: -36, z: 28, floor: 2, room: "highsky", kind: "table", color: 0x8b5bff, inWorld: true },
  { id: "slots14", label: "Slots", emoji: "🎰", screen: "slots", x: 40, z: -4, floor: 2, room: "obsdeck", kind: "slot", color: 0x36c2ff, inWorld: true },

  // ── Rooftop sky garden: Xtreme Hold'em under the gazebo ──
  { id: "rooftop_xtreme", label: "Sky Hold'em", emoji: "♠️", screen: "xtreme", x: 30, z: -8, floor: 3, room: "roofdeck", kind: "table", color: 0x46e0c8 },

  // ── Grand roped-off Hold'em pits on the open upper mezzanines (floors 1-2) ──
  { id: "xtreme_pit1", label: "Xtreme Hold'em", emoji: "♠️", screen: "xtreme", x: -16, z: 11, floor: 1, room: "mezz2", kind: "table", color: 0x46e0c8 },
  { id: "texas_pit1", label: "Texas Hold'em", emoji: "🃏", screen: "poker", x: 16, z: 11, floor: 1, room: "mezz2", kind: "table", color: 0xffd24a, multiplayer: true, seats: 6 },
  { id: "xtreme_pit2", label: "Xtreme Hold'em", emoji: "♠️", screen: "xtreme", x: -16, z: 11, floor: 2, room: "mezz3", kind: "table", color: 0x46e0c8 },
  { id: "texas_pit2", label: "Texas Hold'em", emoji: "🃏", screen: "poker", x: 16, z: 11, floor: 2, room: "mezz3", kind: "table", color: 0xffd24a, multiplayer: true, seats: 6 },
  ...NUGGET_STATIONS,
];

/** How close (world units) you must be to a station to get the Enter prompt. */
export const STATION_INTERACT_RANGE = 4.2;

/** Hard collision radius — tight to the actual prop so you can walk right up to
 *  (and between) games instead of being held off by a big invisible circle. */
export function stationCollideRadius(s: Station): number {
  switch (s.kind) {
    case "table":
    case "wheel": return 1.7; // felt table / wheel footprint
    case "slot": return 0.9;  // cabinet
    case "tv": return 0;      // wall-mounted — no floor collision
    default: return 0.8;      // kiosk / atm / desk / terminal
  }
}

export function stationById(id: string | null | undefined): Station | undefined {
  return id ? STATIONS.find((s) => s.id === id) : undefined;
}
