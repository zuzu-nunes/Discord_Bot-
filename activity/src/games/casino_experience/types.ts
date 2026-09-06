// Shared contract between the casino-floor WebSocket room (cogs/activity_api.py)
// and the three.js client. The floor is a pure presence / position-sync hub —
// no economy here; money only moves inside the games launched from a station.

export interface AvatarLook {
  skin: number;
  hair: number;
  shirt: number;
  pants: number;
  hat: number;
  /** Outfit style index (jacket/dress/vest/etc.); optional for back-compat with
   *  older clients — defaults to 0 (plain) via normalizeLook. */
  outfit?: number;
  /** Body gender — affects stripper approach logic + the nude-body treatment.
   *  Optional for back-compat; defaults to "male" via normalizeLook. */
  gender?: "male" | "female";
  /** Strip-club nudity toggle — when true the avatar is built bare (gendered).
   *  Not persisted; toggled in-world. Defaults false. */
  nude?: boolean;
  // ── Strip-club anatomy sliders (all 0..1, default 0.5 via normalizeLook). Male:
  //    penis length / girth / balls size. Female: breast size / "tightness" (higher =
  //    tighter = smaller crotch hole). Persisted with the rest of the look. ──
  penisLen?: number;
  penisGirth?: number;
  ballsSize?: number;
  breastSize?: number;
  tightness?: number;
}

/** Intimate position used by a private-room act (mirrors StripperState.position). */
export type ActPosition = "ride" | "reverse" | "doggy" | "seated" | "behind" | "knees";

/** A strip-club act a player is performing, broadcast so others render a partner
 *  stripper paired to that player. `sid` is the server roster stripper id. */
export interface ActPose {
  sid: string;
  kind: "lap" | "hookup" | "bj" | "male_sex" | "spill" | "nude" | null;
  room: number | null; // private-room index (0/1), null = open floor
  pos: ActPosition | null;
  nude: boolean;
  phase: number; // 0..1 act progress (drives the synced grind/thrust beat)
}

/** Server-owned shared stripper. Everyone renders these so the club is consistent
 *  and engagement is exclusive. `by` = the pid of the player currently with her. */
export interface StripperRec {
  sid: string;
  name: string;
  look: Partial<AvatarLook>;
  x: number; // LIVE for kind:"roam" (server-driven wander), home spot otherwise
  z: number;
  ry: number;
  kind: "pole" | "stage" | "floor" | "roam"; // pole/stage = decorative, floor = engageable, roam = server-driven roamer
  male: boolean;
  state: "idle" | "engaged";
  by: string | null;
  act: ActPose | null;
  floor?: number; // which casino level the roamer is on (cross-floor cull)
  anim?: "idle" | "walk"; // roamer walk/idle cycle
}

export interface FloorPlayer {
  pid: string;
  uid: number;
  name: string;
  x: number;
  z: number;
  ry: number; // facing yaw (radians)
  floor: number; // building level (0 = ground) — for cross-floor visibility cull
  y: number; // exact walking-surface height (stairs/elevator make this != floor base)
  anim: "idle" | "walk";
  vice: "drink" | "drug" | null; // active drink/smoke gesture (so others see it)
  emote: string | null; // active emote id (wave/dance/clap/cheer/bow), so others see it
  station: string | null; // station id the player is currently playing, if any
  look: Partial<AvatarLook>;
  dance: string | null; // active dance style id (nightclub), null when not dancing
  alarm: string | null; // alarm zone id this player just pulled (so others see/hear it), null otherwise
  act: ActPose | null; // active strip-club act, null when not performing
  striproom: number | null; // private-room index (0/1) this player is inside, null otherwise
  nude: boolean; // bare body right now (strip club toggle / during an act), so others see it
  arousal: number; // 0..1 soft→hard, so others see the live erection/bulge
  kart?: boolean; // riding a go-kart at Apex (remotes render a kart under the avatar)
  kart_idx?: number; // pit slot they took (0-3) — picks the kart colour, hides the parked copy
}

/** Apex kart race — server-owned join window / countdown / standings. Laps are
 *  client-reported; podium PRIZES are server-paid for multiplayer grids only,
 *  scaled by grid size (see _RACE_PRIZE_BASE). Absent/null when no race is up. */
export interface RaceView {
  state: "counting" | "running" | "results";
  laps: number; // laps to finish
  start_in: number; // seconds until GO (counting only)
  entrants: { pid: string; name: string; slot: number; laps: number; last_ms: number | null; place: number | null; prize?: number | null }[];
  /** Quickest split anyone on this grid has done for each of the 4 sectors, and
   *  who holds it — the HUD lights a bar gold when the holder is you. */
  sectors?: (number | null)[];
  sector_pids?: (string | null)[];
}

// ── Shared multiplayer blackjack tables (station.shared) ────────────────────
// One live blackjack round everyone at the table plays together, driven by the
// server over the SAME floor socket (table_sit / table_bet / table_act /
// table_leave up; this view rides every snapshot). Card format matches the solo
// blackjack ({rank, suit}); the dealer's hole card arrives as rank "?" until
// the dealer phase, which the felt renders as a face-down back.
export interface TableCardView {
  rank: string;
  suit: string;
}

export interface TableSeatView {
  pid: string;
  name: string;
  bet: number; // 0 = seated but not in this round (spectating)
  cards: TableCardView[];
  score: number;
  done: boolean;
  result: string | null; // win/loss/push/blackjack once the round pays out
  net: number | null; // effective net at payout (buffs already applied)
}

export interface TableView {
  state: "betting" | "acting" | "dealer" | "payout";
  ends_in: number | null; // seconds left in the phase / current turn (null = betting not armed)
  turn: string | null; // pid whose turn it is (acting phase)
  dealer: TableCardView[];
  dealer_score: number | null; // hidden (null) until the dealer phase
  seats: TableSeatView[];
}

export interface FloorSnapshot {
  type: "snapshot";
  you: string; // your pid
  players: FloorPlayer[];
  strippers: StripperRec[]; // shared server-owned roster
  traffic_t: number; // server-authoritative traffic-signal cycle clock (PR2)
  race?: RaceView | null;
  tables?: Record<string, TableView>; // shared blackjack tables (empty ones omitted)
}

export interface FloorError {
  type: "error";
  error: string;
}

/** Proximity chat line relayed by the server to players near the sender
 *  (same floor, within earshot). Client sends `{type:"chat", text}` up. */
export interface FloorChat {
  type: "chat";
  pid: string; // sender pid (may be your own — the server echoes to the sender too)
  name: string;
  text: string; // server-sanitized: whitespace-collapsed, length-clamped
}

export type FloorMessage = FloorSnapshot | FloorError | FloorChat;

/** Pose the client reports up to the server (~12 Hz). */
export interface LocalPose {
  x: number;
  z: number;
  ry: number;
  floor: number;
  y: number;
  anim: "idle" | "walk";
  vice: "drink" | "drug" | null;
  emote: string | null;
  station: string | null;
  dance: string | null; // current dance style id, null when not dancing
  alarm: string | null; // alarm zone id when THIS client just pulled an alarm (only the originator broadcasts it)
  act: ActPose | null; // strip-club act this client is performing, null otherwise
  striproom: number | null; // private-room index (0/1) this client is inside, null otherwise
  nude: boolean; // this client's bare-body state, broadcast so others render it
  arousal: number; // 0..1 soft→hard, broadcast so others render the live bulge/erection
  kart?: boolean; // riding a go-kart at Apex right now
  kart_idx?: number; // pit slot we took (0-3), broadcast so remotes match colour + hide the parked kart
}
