import * as THREE from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { GTAOPass } from "three/examples/jsm/postprocessing/GTAOPass.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { SMAAPass } from "three/examples/jsm/postprocessing/SMAAPass.js";
import { buildAvatar, animateAvatar, makeNameSprite, normalizeLook, SKINS } from "../avatars";
import { buildDecor, kartWorld, CASHIER_POS, type BathroomHandles, type StripDoorHandle } from "../decor";
import { KartSim, KART_DESK, KART_PITS, KART_COLORS, KART_RIDE_HEIGHT, KART_SEAT_LIFT, makeRideKart } from "../karting";
import { KartFx } from "../kartFx";
import { stopKartAudio } from "../kartAudio";
import { poseLapDance, poseFreestyle, poseKneel, poseBentOver, type Dancer, type DanceStyle } from "../strippers";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { buildBuilding, mergeSceneStatics, insideVenueInterior, type DoorHandle, type ElevatorBuild, type DiscoTile } from "../building";
import { WORLD, WALLS, FLOOR_RISE, floorBaseY, roomAt, type RoomSpec } from "../layout";
import { stairAt, elevatorAt } from "../surfaces";
import { STATIONS, STATION_INTERACT_RANGE, stationCollideRadius, stationById, NUGGET_STATIONS, type Station } from "../stations";
import type { AvatarLook, FloorPlayer, LocalPose, ActPose, StripperRec } from "../types";
import { setClubIntensity, stopClubAudio } from "../../../clubAudio";
import { playFootstep, stopFootstepAudio, type Surface } from "../footstepAudio";
import { updateCasinoAmbience, stopCasinoAmbience } from "../casinoAmbience";
import { updateCrosswalkAudio, stopCrosswalkAudio } from "../crosswalkAudio";
import { setZoneAlarmGain } from "../../../alarmAudio";
import { feltMaterial, slotReelTexture, onPbrStreamIdle } from "../pbrTextures";
import { setMaxAnisotropy } from "../textureQuality";
import * as traffic from "./systems/traffic";
import * as stripclub from "./systems/stripclub";
import * as machines from "./systems/machines";
import * as bathrooms from "./systems/bathrooms";
import * as npcs from "./systems/npcs";
import * as elevators from "./systems/elevators";
import * as fx from "./systems/fx";
import * as karting from "./systems/karting";
import * as camera from "./systems/camera";
import type { NpcCar } from "./systems/traffic";
import { makeDustMotes, type DustMotes } from "./dustMotes";
import { makePetalFall, type PetalFall } from "./petals";
import { applyAnimeGrade, applyStylePalette, getWorldStyle, isAnime } from "../worldStyle";
import { rakedGravelMaterial } from "../animeInteriors";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
// Extracted out of this file — pure factories and helpers that never touch scene
// state, so they don't belong on the class.
import { PLINKO_PITCH, PLINKO_TOP, PLINKO_DY, PLINKO_ROWS } from "./gameProps";
import { liftFloorTex, makeBubbleSprite } from "./overlays";
import { EMOTE_DUR, applyEmotePose, makeViceProp, addToplessExtras, type PoseParts } from "./avatarExtras";
import { round2, lerpAngle, seatTransform, near, disposeGroup, FrameClock } from "./sceneUtils";

const WORLD_PAD = 0.7; // keep the player circle just inside the perimeter walls
const WALK_SPEED = 7.2; // units / second
const SPRINT_MULT = 1.75; // hold Shift to sprint
const JUMP_VELOCITY = 8.0; // initial up-speed on Space (clears a half-wall)
const GRAVITY = 22.0; // downward accel (units / s²)
const LOOK_SENS = 0.0052; // radians per px of horizontal drag
// Vertical look range — wide so you can crane nearly straight up/down (free-look).
const PITCH_MIN = -1.35, PITCH_MAX = 1.45;
const PLAYER_RADIUS = 0.5;
// How quickly the avatar's body swings to face its travel direction. Lower =
// snappier turn. Used as the base of a frame-rate-independent lerp (~0.2/frame).
const TURN_RESPONSE = 0.0000005;
// How quickly the camera eases to sit behind the walking direction (gentle, so
// it assists rather than fights you; suspended while you drag to look).
const CAM_FOLLOW_RESPONSE = 0.12;

// ── Light-momentum movement tuning ──────────────────────────────────────────
// Velocity eases toward the input target via a frame-rate-independent
// exponential approach: k = 1 - exp(-dt/tau). Smaller tau = snappier.
const ACCEL_TAU = 0.085;        // ramp up to speed (~0.13s to ~80%) — stays responsive
const DECEL_TAU = 0.11;         // coast to a stop when input releases (~0.16s) — no skating
const MOVE_EPS = 0.25;          // below this speed (units/s) we count as standing still
// Collide-and-slide resolution: sub-step long moves so a single big frame can't
// tunnel through a thin wall, and run a few settle passes so a push out of one
// collider that lands inside another still resolves cleanly.
const MAX_STEP = PLAYER_RADIUS * 0.5; // cap per-substep travel at half the body radius
const RESOLVE_ITERS = 3;

/** Push a player-radius circle centred at (p.x, p.z) out of an axis-aligned box,
 *  along the shortest vector to the box surface. This is true circle-vs-AABB
 *  closest-point resolution: walking into a face removes only the perpendicular
 *  component (so you slide along it), and corners push out diagonally (so they
 *  feel round instead of snapping between edges like the old min-axis test). */
export function pushOutAABB(p: THREE.Vector3, minX: number, maxX: number, minZ: number, maxZ: number) {
  const cx = THREE.MathUtils.clamp(p.x, minX, maxX);
  const cz = THREE.MathUtils.clamp(p.z, minZ, maxZ);
  const nx = p.x - cx, nz = p.z - cz;
  const d2 = nx * nx + nz * nz;
  if (d2 > 1e-8) {
    // Centre is outside the box — only act when the circle actually overlaps.
    if (d2 >= PLAYER_RADIUS * PLAYER_RADIUS) return;
    const d = Math.sqrt(d2);
    const push = PLAYER_RADIUS - d;
    p.x += (nx / d) * push;
    p.z += (nz / d) * push;
  } else {
    // Centre is inside the box (deep penetration — rare with sub-stepping):
    // eject along the least-penetration axis to just outside the nearest face.
    const dl = p.x - minX, dr = maxX - p.x, dn = p.z - minZ, df = maxZ - p.z;
    const m = Math.min(dl, dr, dn, df);
    if (m === dl) p.x = minX - PLAYER_RADIUS;
    else if (m === dr) p.x = maxX + PLAYER_RADIUS;
    else if (m === dn) p.z = minZ - PLAYER_RADIUS;
    else p.z = maxZ + PLAYER_RADIUS;
  }
}

interface AABB { minX: number; maxX: number; minZ: number; maxZ: number; floor: number; top: number; bottom?: number; }
// A walkable surface the player can stand on / ramp up. `axis` "flat" = level at yLo;
// "x"/"z" = linearly interpolate yLo→yHi from min to max along that axis (a ramp).
interface Platform { minX: number; maxX: number; minZ: number; maxZ: number; yLo: number; yHi: number; axis: "x" | "z" | "flat"; }

// ── Elevator runtime (one per ElevatorBuild) ───────────────────────────────
export const ELEV_SPEED = 4.2;    // cab travel speed (units / sec)
export const ELEV_DOOR_T = 1.1;   // seconds to fully open / close the doors
export const ELEV_DWELL = 4.0;    // seconds the doors hold open with nobody aboard
interface ElevRT {
  b: ElevatorBuild;
  floors: number[];
  cx: number; cz: number;  // shaft centre (proximity / clamp)
  y: number;               // current cab height
  atFloor: number;         // floor the cab is parked at / departing from
  destFloor: number;       // requested destination
  phase: "idle" | "moving" | "opening" | "dwell" | "closing";
  door: number;            // 0 closed .. 1 fully open
  dwellUntil: number;
}

interface RemoteRec {
  group: THREE.Group;
  tag: THREE.Sprite;
  target: THREE.Vector3;
  targetRy: number;
  anim: "idle" | "walk";
  phase: number;
  lookKey: string;
  name: string;
  floor: number;   // which level they're on (cross-floor visibility cull)
  baseY: number;   // smoothed walking-surface height
  targetY: number; // synced height to lerp toward
  viceUntil: number;            // clock time their drink/smoke gesture ends
  viceProp?: THREE.Object3D;    // mug/cigarette in their hand during it
  emoteId?: string;             // active emote id
  emoteUntil: number;           // clock time their emote ends
  dance: string | null;         // active dance style id (from FloorPlayer)
  act: ActPose | null;          // strip-club act this remote is performing (drives the partner)
  partner?: {                   // synced stripper paired to this remote during an act
    group: THREE.Group;
    jiggle?: THREE.Object3D[];
    sid: string;
    phase: number;              // locally-advanced grind/thrust phase, re-synced toward act.phase
  };
  commentSprite?: THREE.Sprite; // canned strip-room comment bubble over their head
  commentUntil?: number;        // clock time the comment bubble expires
  nude: boolean;                // bare body (drives which meshes are built + jiggle)
  arousal: number;              // 0..1 live hardness, drives bulge/penis like stepPatron
  jiggle?: THREE.Object3D[];    // bare-skin jiggle bits (chest/penis) when nude
  clothedBulge?: THREE.Mesh;    // the pants bulge (tented by arousal) when clothed + male
  kartMesh?: THREE.Group;       // go-kart under them while their pose says kart:true
  kartIdx?: number;             // pit slot that kart came from (drives its colour + hides the parked copy)
}

/** A server-authoritative roaming stripper (kind:"roam"): the server drives her wander
 *  + crossing and broadcasts her live x/z/ry/anim, so everyone renders her in the same
 *  spot. Built topless; hidden while engaged (the engaging client renders the act). */
interface RoamerRec {
  group: THREE.Group;
  jiggle?: THREE.Object3D[];
  target: THREE.Vector3;
  targetRy: number;
  anim: "idle" | "walk";
  floor: number;
  baseY: number;
  phase: number;
  sid: string;
  lookKey: string;
}

/** Roaming-stripper behaviour state. Female strippers proposition the player (offer →
 *  lap → ask-follow → lead to a private room); the male stripper only ever does "lap"
 *  on a player-initiated request. */
export interface StripperState {
  state: "roam" | "offer" | "await_seat" | "lap" | "ask_follow" | "ask_spill" | "spill" | "lead"
    | "male_sex" | "ask_private" | "nude_dance" | "hookup" | "ask_bj" | "bj" | "leave";
  until: number;        // clock time the current timed phase ends
  cooldown: number;     // next clock time eligible to proposition again
  amp: number;          // per-NPC dance amplitude variance
  idleStyle: DanceStyle; // freestyle danced while paused
  venue?: "club" | "roam_lap" | "roam_vip"; // promoted-roamer flavor: lap-only, or floor-2 VIP full act
  roomIdx?: number;     // chosen private room (index into STRIP_PRIVATE_ROOMS) when leading
  leadStep?: number;    // 0=approach, 1=door, 2=inside — waypoint funnel through the doorway
  stuckT?: number;      // seconds spent blocked against geometry (drives a repath/skip)
  privNude?: boolean;   // paid nude private dance (skirt off inside the room)
  didSpill?: boolean;   // "spill mess" FX already fired this round
  spillTarget?: "face" | "ground"; // where the male spill lands (face = screen overlay)
  insideFemale?: boolean; // male "inside" act: patron is female (seated, penetrated from front)
  moanAt?: number;      // next clock time eligible to vocalise during an intimate act
  climaxUntil?: number; // clock time the climax shudder/arch overlay runs until
  cleanupUntil?: number; // post-act "wipe off" beat before she wanders away
  exitStep?: number;    // walking back OUT of a private room through the doorway (0=door,1=floor)
  position?: "ride" | "reverse" | "doggy" | "seated" | "behind" | "knees"; // player-chosen sex position
}

export interface Npc {
  group: THREE.Group;
  pos: THREE.Vector3;
  target: THREE.Vector3;
  ry: number;
  speed: number;
  phase: number;
  repath: number;
  room: RoomSpec; // current wander room (changes floor when a traveller uses the stairs)
  floor: number;  // current floor (may differ from room mid-climb)
  y: number;      // current walking height (stairs make this != floor base)
  travels: boolean; // will ride the stairs between floors
  climb: { dir: 1 | -1; onStair: boolean; exitZ: number } | null; // active stair trip
  seated?: boolean; // a stationary patron posed in a seat (no wandering)
  kind?: "hooker" | "waitress" | "topless" | "stripper" | "bartender"; // special roaming types
  faceRy?: number; // bartenders: bar-front facing to settle into while dwelling
  /** Lazily-built draw-call LOD: the jointed meshes, and the single baked mesh
   *  that stands in for them past NPC_LOD_DIST. null until first needed. */
  lod?: { parts: THREE.Mesh[]; lod: THREE.Mesh[] } | null;
  lodFar?: boolean;
  /** Set when a leg ended stuck, so the NEXT target skips station loitering and
   *  takes open floor instead. Without it a walker that can't reach a table just
   *  re-rolls onto the same one (stations win the pick 80% of the time) and
   *  stalls again on a 1.5s cycle — visible as one NPC juddering in place
   *  forever. Cleared by npcPickTarget when it honours it. */
  avoidStations?: boolean;
  male?: boolean;                // gender flag (male stripper = player-initiated only)
  sid?: string;                  // shared-roster stripper id (engageable strippers only)
  strip?: StripperState;         // stripper behaviour state machine (kind === "stripper")
  jiggle?: THREE.Object3D[];     // secondary-motion bits (chest/ponytail) to wobble
  greetUntil?: number;           // clock time the "hey baby" bubble is shown until
  greetCooldown?: number;        // next clock time eligible to approach a player
  approachPlayer?: boolean;      // currently walking over to greet the player
  bubble?: THREE.Sprite;         // active speech bubble above the NPC
  dwellUntil?: number;           // loitering by a game until this clock time (stand still)
  dwellYaw?: number;             // facing to hold while loitering (toward the game)
  gestureId?: string;            // active idle gesture (wave/clap/cheer/…) emote id
  gestureUntil?: number;         // clock time the gesture ends
  nextGesture?: number;          // earliest clock time eligible for the next gesture
  lastD?: number;                // no-progress watchdog: distance-to-target at the last gain
  noProgressT?: number;          // no-progress watchdog: seconds walked without closing on the target
}

/** Walking-progress watchdog for wandering NPCs: returns true once the mover has
 *  gone ~1.5s without closing on its target. Collision resolution slides a walker
 *  TANGENTIALLY along obstacles, so an unreachable waypoint (behind a bar counter,
 *  across a round gaming table) keeps it moving forever while its heading chases
 *  the target — the visible "spinning in circles" bug. A zero-motion stuck check
 *  can't catch that (the NPC never stops); net progress toward the target can.
 *  npcPickTarget resets the state when a fresh target is chosen. */
export function npcStalled(n: Npc, d: number, dt: number): boolean {
  if (n.lastD == null || d < n.lastD - 0.05) { n.lastD = d; n.noProgressT = 0; return false; }
  n.noProgressT = (n.noProgressT ?? 0) + dt;
  if (n.noProgressT < 1.5) return false;
  n.lastD = undefined; n.noProgressT = 0;
  return true;
}

// Stair-using NPC travel: the stairs run at x≈41, z 32 (bottom) → 18 (top). The
// open stair-connected room on each floor (where a traveller wanders + boards).
export const NPC_STAIR_X = 40, NPC_STAIR_BOTTOM_Z = 28, NPC_STAIR_TOP_Z = 16;
export const NPC_TOP_FLOOR = 3;
export const NPC_ZONE_ROOM: Record<number, string> = { 0: "atrium", 1: "skyfloor", 2: "obsdeck", 3: "roofdeck" };

export type BathroomNear = "stall" | "sink" | "dryer" | "towel";

export interface SceneOpts {
  /** Fired (with the station, or null) whenever the nearest-in-range station
   *  changes — drives the React "Enter" prompt. */
  onNear: (station: Station | null) => void;
  /** Fired once when the player walks into an exterior door — the React shell
   *  raises the "leave the casino?" confirmation. */
  onExitRequest?: () => void;
  /** Nearest "vice" vendor changed (a bar to order drinks, or the dealer NPC). */
  onNearVice?: (kind: "bar" | "dealer" | null) => void;
  /** Walked up to / away from the flavor cashier NPC (drives the speech bubble). */
  onNearCashier?: (near: boolean) => void;
  /** Walked up to / away from a fire-alarm pull station (drives the pull prompt). */
  onNearAlarm?: (near: boolean) => void;
  /** Near a sittable seat (drives the Sit prompt). */
  onNearSeat?: (near: boolean) => void;
  /** A roaming female stripper is propositioning the player — `{kind:"lap"}` for the
   *  initial offer, `{kind:"follow"}` after a lap dance, or null when the offer is
   *  withdrawn/answered. Drives the Yes/No HUD prompt; answer via answerStripperOffer. */
  onStripperOffer?: (offer: { kind: "lap" | "follow" | "spill" | "private3" | "bj"; name?: string } | null) => void;
  /** Trigger the patron's-eye "spill mess" screen overlay (white drips, ~4s). */
  onFaceSpill?: () => void;
  /** Climax beat — drives a brief warm heartbeat vignette pulse on the HUD. */
  onClimax?: () => void;
  /** Active-act position controls (pick a position / finish), or null when no act is running. */
  onActControls?: (c: { positions: { id: string; label: string }[]; current: string } | null) => void;
  /** Crowd hype/applause level (0..1) during an open-floor show, or null when none. */
  onActHype?: (level: number | null) => void;
  /** Standing next to the (player-initiated) male stripper — drives the "ask for a
   *  dance" prompt; request via requestStripperDance. */
  onNearStripper?: (near: boolean) => void;
  /** Standing next to a roaming stripper (server-driven) — drives the "get a dance"
   *  prompt; engage via engageRoamer. */
  onNearRoamer?: (near: boolean) => void;
  /** The scene force-dressed the player after an act (e.g. the floor-2 VIP act ends) —
   *  lets React clear its local nudity state so the in-club toggle stays in sync. */
  onForceDress?: () => void;
  /** Entered/left the strip club interior — drives the in-world "go nude" toggle. */
  onStripClub?: (inClub: boolean) => void;
  /** Near an interactive bathroom fixture (drives the use-stall / wash / dry /
   *  paper-towel prompt), or null when away from all of them. */
  onNearBathroom?: (kind: BathroomNear | null) => void;
  /** A paper-towel toss finished: `true` = swish (in the bin), `false` = miss,
   *  `null` = cancelled before throwing. Drives the result toast + the reward. */
  onTossEnd?: (swish: boolean | null) => void;
  /** The held towel was just released (click) — drives the throw SFX. */
  onTossThrow?: () => void;
  /** Elevator UI state changed: "call" (near a landing) or "ride" (in the cab),
   *  or null when neither applies. Drives the call / floor-select panel. */
  onElevator?: (info: { mode: "call" | "ride"; floors: number[]; current: number; dest: number; moving: boolean } | null) => void;
  /** Fired when the player moves into or out of a room. */
  onRoomChange?: (roomId: string | null) => void;
  /** Fired when the local player is run over by an NPC car (React applies the fine). */
  onCarHit?: () => void;
  /** Background GPU warm-up (shader precompiles / texture streaming) started or
   *  finished — drives the corner loading spinner. */
  onBusy?: (busy: boolean) => void;
  /** Standing next to a mountable pit kart at Apex (drives the Drive prompt). */
  /** `atDesk` distinguishes renting from reception from taking a parked kart,
   *  so the prompt can say which. */
  onNearKart?: (near: boolean, atDesk: boolean) => void;
  /** ~5 Hz kart telemetry while riding (speed u/s + live/last/best lap ms), or
   *  null once on dismount. Drives the kart HUD. */
  onKart?: (s: {
    speed: number; drifting?: boolean; lapMs: number | null; lastMs: number | null; bestMs: number | null;
    /** Live gap to your best lap at this point on the track, ms (+ = slower). */
    deltaMs?: number | null;
    draft?: number;          // 0..1 slipstream strength
    sectorIdx?: number;      // sector just completed, for the flash
    sectorBest?: boolean;    // ...and whether it was a personal best
    sectors?: (number | null)[];
  } | null) => void;
  /** A lap was completed (ms, and whether it set a new personal best). */
  onKartLap?: (ms: number, best: boolean) => void;
  /** Fired when the player enters/leaves audible range of an active alarm (gates the
   *  red on-screen alarm flash so it only shows near a system in alarm). */
  onAlarmAudible?: (audible: boolean) => void;
  /** Fired when a REMOTE player's pulled alarm is first observed, so React can run
   *  the same audio/flash FX (the scene already handles the 3D strobes). */
  onRemoteAlarm?: (zone: string) => void;
  /** Send a raw message up the casino-floor WebSocket (strip_engage / strip_release /
   *  strip_tip_room / strip_say). Wired by CasinoExperience to the live socket. */
  sendFloor?: (msg: unknown) => void;
  /** Local player entered/left a private strip room (index 0/1, or null). Drives the
   *  spectator tip/comment HUD. */
  onStripRoom?: (room: number | null) => void;
  /** Initial graphics-quality settings (defaults to the "high" preset). */
  quality?: QualitySettings;
}

// ── Graphics quality ────────────────────────────────────────────────────────
// The casino is fill-rate bound (a deep, complex scene rendered through a heavy
// post stack: GTAO → bloom → grade). These knobs let weaker machines drop the
// expensive passes / internal resolution instead of running at a crippled FPS.
export type QualityPreset = "low" | "medium" | "high";

/** Environment reflections: none, some (glass/metal only — drops the matte stuff like
 *  flooring + fire alarms), or all surfaces. */
export type ReflectionLevel = "none" | "some" | "all";

/** Tone-mapping curve — how HDR scene values are compressed to display range.
 *
 *  "aces" is the long-standing look. Its highlight rolloff desaturates hard
 *  toward white, which is exactly wrong for this scene: the hot pink/cyan neon
 *  the casino is built around washes out to pale grey-pink precisely where it
 *  should be most vivid.
 *
 *  "agx" holds hue much further into the highlights, so neon stays neon at full
 *  intensity. It's flatter overall, hence AGX_EXPOSURE_COMP below.
 *
 *  Kept a user choice rather than a silent swap: decor.ts's traffic-signal
 *  hues (the pure RED/YEL/GRN) were picked against the ACES response, so the
 *  two curves are a genuine A/B, not a strict upgrade. */
export type ToneMapCurve = "aces" | "agx";

/** What the dev perf HUD reads each tick. */
export interface RenderStats {
  calls: number; triangles: number; programs: number;
  geometries: number; textures: number;
  /** CPU ms in simulation, and CPU ms submitting the render. Neither includes
   *  GPU execution: small values plus a low framerate means GPU-bound. */
  simMs: number; submitMs: number;
  heading: string;
}

export interface QualitySettings {
  preset: QualityPreset | "custom";
  /** Stored-settings version — see QUALITY_VERSION in CasinoExperience. Lets a
   *  changed default actually reach clients that already saved the old one. */
  v?: number;
  pixelRatioCap: number;   // max internal pixel ratio (before dynamic scaling)
  dynamicRes: boolean;     // auto-scale internal resolution under sustained load
  ao: boolean;             // ground-truth ambient occlusion (GTAOPass) — pricey
  bloom: boolean;          // neon bloom (UnrealBloomPass)
  smaa: boolean;           // subpixel morphological antialiasing (SMAAPass) — cheap edge cleanup
  motes: boolean;          // airborne dust cloud (off by default — reads as snow, see dustMotes.ts)
  toneMap: ToneMapCurve;   // HDR→display curve; "agx" keeps neon saturated in the highlights
  shadows: boolean;        // real-time shadow map (per-frame depth pass)
  reflections: ReflectionLevel; // PBR env-map reflection coverage
  decorCull: number;       // distance (world units) past which static decor avatars hide
  brightnessPct: number;   // personal relative brightness (-100..+100; 0 = tuned default)
  reduceStrobing: boolean; // accessibility: slow gentle alarm blink instead of sharp 1 Hz strobe pops (no light cones)
}

const QUALITY_PRESETS: Record<QualityPreset, Omit<QualitySettings, "preset">> = {
  // Low = the recommended/default look. Many players run this as a SECOND game with
  // their GPU already loaded, so the lightest tier still looks good: no bloom/shadows/
  // AO and no dynamic-res thrash, just "some" reflections. Tested well across machines.
  // SMAA is OFF here. It went on at every tier initially, on the reasoning that a
  // fixed 3-quad cost is cheap — but those quads are FULL device resolution, and
  // Low exists precisely for people running this alongside something else. Low is
  // the lean tier; it stays lean. Available as a toggle, on by default from Medium.
  low:    { toneMap: "aces" as const, motes: false, pixelRatioCap: 1.5, dynamicRes: false, ao: false, bloom: false, shadows: false, smaa: false, reflections: "some", decorCull: 50, brightnessPct: 0, reduceStrobing: false },
  // Balanced: add the cheap vibe wins — neon bloom + shadows + dynamic resolution.
  medium: { toneMap: "aces" as const, motes: false, pixelRatioCap: 1.5, dynamicRes: true,  ao: false, bloom: true,  shadows: true,  smaa: true, reflections: "some", decorCull: 50, brightnessPct: 0, reduceStrobing: false },
  // Full fidelity: everything on, including AO + full reflections.
  high:   { toneMap: "aces" as const, motes: false, pixelRatioCap: 1.5, dynamicRes: true,  ao: true,  bloom: true,  shadows: true,  smaa: true, reflections: "all",  decorCull: 55, brightnessPct: 0, reduceStrobing: false },
};

export function presetQuality(p: QualityPreset): QualitySettings {
  return { preset: p, ...QUALITY_PRESETS[p] };
}

// Default to the Low preset (the recommended lean look) so new players start light
// and can opt into Medium/High via the ⚙️ Graphics panel.
export const DEFAULT_QUALITY: QualitySettings = {
  preset: "low", ...QUALITY_PRESETS.low,
};

// Tuned scene exposure (the intended "ambiance" look — bright by default). The
// per-user brightness slider is a RELATIVE control: brightnessPct in [-100, +100]
// nudges this up (brighter) or down (more ambiance) without changing the baseline
// for everyone else. pct=0 → BRIGHT_EXPOSURE; +100 → ×1.5; -100 → ×0.5.
export const BRIGHT_EXPOSURE = 1.55;
export const BRIGHTNESS_PCT_RANGE = { min: -100, max: 100 } as const;
const BRIGHTNESS_SPAN = 0.5;
// AgX sits noticeably flatter/darker than ACES at the same exposure (it trades
// contrast for highlight hue retention), so the scene needs a nudge to land at
// the same perceived brightness. Tuning knob — raise if AgX reads murky.
const AGX_EXPOSURE_COMP = 1.18;

function toneMappingFor(curve: ToneMapCurve): THREE.ToneMapping {
  return curve === "agx" ? THREE.AgXToneMapping : THREE.ACESFilmicToneMapping;
}

// Pre-blur applied to the PMREM environment's sharpest mip.
//
// This was 0.35, which three clamps and warns about on every build:
//   samples = 1 + floor(3 * sigma / (PI / (2 * pixels)))   capped at 20
// With the default 256px base LOD (pixels = 255) that caps sigma at
//   19 * PI / (6 * 255) ~= 0.039
// so 0.35 asked for 171 taps, got 20, and delivered a truncated kernel rather
// than the blur it looked like it was requesting. The warning was accurate: the
// value was never doing what it said.
//
// Note this only softens the roughness-0 mip. PMREM already provides
// progressively blurrier mips for rougher materials, and almost everything here
// is rough, so the practical difference shows up on mirror-like surfaces — the
// marble walkway, chrome, glass. If those now read too sharp, this is the knob.
const ENV_BLUR_SIGMA = 0.039;

// ── Player-following shadow frustum ──────────────────────────────────────────
// Half-width of the shadow box, in world units. 24 → a 48-unit square, which
// reaches past the fog start (40) so nothing the player can actually see loses
// its shadow, while keeping ~2.3 cm per texel on the 2048 map.
const SHADOW_HALF = 24;
// Where the key light sits RELATIVE to the box centre (was its absolute world
// position). Direction is unchanged from the original fixed light, so the scene
// keeps the same shadow angle — only the coverage moved.
const SHADOW_OFFSET = new THREE.Vector3(12, 30, 10);
const SHADOW_UP = new THREE.Vector3(0, 1, 0);
const SHADOW_ORIGIN = new THREE.Vector3(0, 0, 0);
// World→light-space rotation and its inverse. The light direction is constant, so
// this basis is fixed and can be built once. Texel snapping HAS to happen in this
// space: rounding the centre on world axes doesn't align it to the shadow map's
// grid (the light basis is rotated relative to world), which leaves the exact
// edge crawl the snap exists to remove.
const SHADOW_ROT = new THREE.Quaternion().setFromRotationMatrix(
  new THREE.Matrix4().lookAt(SHADOW_OFFSET, SHADOW_ORIGIN, SHADOW_UP),
);
const SHADOW_ROT_INV = SHADOW_ROT.clone().invert();

// In-front-of-the-counter zones where a bartender will serve you a drink.
// Sittable seats the player can rest in — positioned + facing + a `lift` (seat
// height to raise the avatar so it sits ON the cushion, not in it). Matches the
// lounge/bar/booth furniture built in decor.ts.
interface SeatPoint { x: number; z: number; ry: number; floor: number; lift: number; recline?: boolean; y?: number; }
export interface SeatedParts { leftLeg: THREE.Object3D; rightLeg: THREE.Object3D; leftKnee: THREE.Object3D; rightKnee: THREE.Object3D; torso: THREE.Object3D; head: THREE.Object3D }
export const SEAT_DROP = 0.6; // every `lift` below was tuned ~0.6 too high — avatars floated above the cushion
export const COUCH = 0.42, STOOL = 0.78, BOOTH = 0.18, CHAIR = 0.28;
/** A stool seat in front of every Nugget slot cabinet (read from the shared station
 *  list so each lines up with the rendered stool). Y-gated per floor. */
function nuggetSeats(): SeatPoint[] {
  return NUGGET_STATIONS.filter((m) => m.kind === "slot").map((m) => {
    const ry = m.ry ?? 0;
    return { x: m.x + Math.sin(ry) * 1.15, z: m.z + Math.cos(ry) * 1.15, ry: ry + Math.PI, floor: 0, lift: STOOL, y: m.y ?? 0 };
  });
}
// PERF: stations pre-bucketed per floor for resolvePoint's hot loop.
const STATIONS_BY_FLOOR = (() => {
  const m = new Map<number, Station[]>();
  for (const s of STATIONS) {
    const f = s.floor ?? 0;
    const arr = m.get(f);
    if (arr) arr.push(s); else m.set(f, [s]);
  }
  return m;
})();

const SEATS: SeatPoint[] = [
  // Ground bar lounge couches.
  { x: -18, z: 25.7, ry: 0, floor: 0, lift: CHAIR }, { x: 18, z: 25.7, ry: 0, floor: 0, lift: CHAIR },
  // Ground bar stools (face the counter, +z).
  { x: -4.5, z: 32.4, ry: 0, floor: 0, lift: STOOL }, { x: -1.5, z: 32.4, ry: 0, floor: 0, lift: STOOL },
  { x: 1.5, z: 32.4, ry: 0, floor: 0, lift: STOOL }, { x: 4.5, z: 32.4, ry: 0, floor: 0, lift: STOOL },
  // Ground diner booths (bench faces +x into the room).
  { x: -42, z: -25, ry: Math.PI / 2, floor: 0, lift: BOOTH }, { x: -42, z: -19, ry: Math.PI / 2, floor: 0, lift: BOOTH },
  { x: -42, z: -13, ry: Math.PI / 2, floor: 0, lift: BOOTH },
  // Ground slot-bank stools — one per cabinet, facing its machine (see buildSlotBanks).
  // North banks (cabinets at z=19.5 facing -z): stool 1.15 in front → z 18.35, face +z.
  { x: -13, z: 18.35, ry: 0, floor: 0, lift: STOOL }, { x: -9, z: 18.35, ry: 0, floor: 0, lift: STOOL },
  { x: 9, z: 18.35, ry: 0, floor: 0, lift: STOOL }, { x: 13, z: 18.35, ry: 0, floor: 0, lift: STOOL },
  // South banks (cabinets at z=-19.5 facing +z): stool → z -18.35, face -z.
  { x: -13, z: -18.35, ry: Math.PI, floor: 0, lift: STOOL }, { x: -9, z: -18.35, ry: Math.PI, floor: 0, lift: STOOL },
  { x: 9, z: -18.35, ry: Math.PI, floor: 0, lift: STOOL }, { x: 13, z: -18.35, ry: Math.PI, floor: 0, lift: STOOL },
  // Floor-1 fountain-cluster couches (face the coffee table).
  { x: -23.3, z: 17, ry: Math.PI / 2, floor: 1, lift: COUCH }, { x: -20.7, z: 17, ry: -Math.PI / 2, floor: 1, lift: COUCH },
  { x: 20.7, z: -16, ry: Math.PI / 2, floor: 1, lift: COUCH }, { x: 23.3, z: -16, ry: -Math.PI / 2, floor: 1, lift: COUCH },
  // Floor-2 fountain-cluster couches.
  { x: -23.3, z: 17, ry: Math.PI / 2, floor: 2, lift: COUCH }, { x: -20.7, z: 17, ry: -Math.PI / 2, floor: 2, lift: COUCH },
  { x: 20.7, z: -16, ry: Math.PI / 2, floor: 2, lift: COUCH }, { x: 23.3, z: -16, ry: -Math.PI / 2, floor: 2, lift: COUCH },
  // Rooftop lounge couches + covered-lounge chairs.
  { x: 20, z: -11.3, ry: 0, floor: 3, lift: COUCH }, { x: 20, z: -8.7, ry: Math.PI, floor: 3, lift: COUCH },
  { x: 0, z: 4.7, ry: 0, floor: 3, lift: COUCH }, { x: 0, z: 7.3, ry: Math.PI, floor: 3, lift: COUCH },
  // Rooftop — third lounge cluster.
  { x: -20, z: -11.3, ry: 0, floor: 3, lift: COUCH }, { x: -20, z: -8.7, ry: Math.PI, floor: 3, lift: COUCH },
  // Rooftop — couch rings around the two garden fire pits.
  { x: -32, z: -22.6, ry: 0, floor: 3, lift: COUCH }, { x: -32, z: -17.4, ry: Math.PI, floor: 3, lift: COUCH },
  { x: -34.6, z: -20, ry: Math.PI / 2, floor: 3, lift: COUCH }, { x: -29.4, z: -20, ry: -Math.PI / 2, floor: 3, lift: COUCH },
  { x: 33, z: -22.6, ry: 0, floor: 3, lift: COUCH }, { x: 33, z: -17.4, ry: Math.PI, floor: 3, lift: COUCH },
  { x: 30.4, z: -20, ry: Math.PI / 2, floor: 3, lift: COUCH }, { x: 35.6, z: -20, ry: -Math.PI / 2, floor: 3, lift: COUCH },
  // Rooftop — bistro stools (pairs flanking each cafe table).
  { x: -39.1, z: 0, ry: Math.PI / 2, floor: 3, lift: STOOL }, { x: -36.9, z: 0, ry: -Math.PI / 2, floor: 3, lift: STOOL },
  { x: 36.9, z: 0, ry: Math.PI / 2, floor: 3, lift: STOOL }, { x: 39.1, z: 0, ry: -Math.PI / 2, floor: 3, lift: STOOL },
  { x: -31.1, z: 8, ry: Math.PI / 2, floor: 3, lift: STOOL }, { x: -28.9, z: 8, ry: -Math.PI / 2, floor: 3, lift: STOOL },
  { x: 28.9, z: 8, ry: Math.PI / 2, floor: 3, lift: STOOL }, { x: 31.1, z: 8, ry: -Math.PI / 2, floor: 3, lift: STOOL },
  // Rooftop — bar stools (face the counter, +z).
  { x: -5, z: 29.8, ry: 0, floor: 3, lift: STOOL }, { x: -2.5, z: 29.8, ry: 0, floor: 3, lift: STOOL },
  { x: 0, z: 29.8, ry: 0, floor: 3, lift: STOOL }, { x: 2.5, z: 29.8, ry: 0, floor: 3, lift: STOOL }, { x: 5, z: 29.8, ry: 0, floor: 3, lift: STOOL },
  // Rooftop — poolside sun loungers (recline, head toward -z, feet +z).
  { x: -11, z: -26, ry: 0.25, floor: 3, lift: CHAIR, recline: true },
  { x: 11, z: -26, ry: -0.25, floor: 3, lift: CHAIR, recline: true },
  // ── Strip: dive bar stools (face the west bar, -x) ──
  { x: -40, z: -134, ry: -Math.PI / 2, floor: 0, lift: STOOL }, { x: -40, z: -130.7, ry: -Math.PI / 2, floor: 0, lift: STOOL },
  { x: -40, z: -127.4, ry: -Math.PI / 2, floor: 0, lift: STOOL }, { x: -40, z: -124.1, ry: -Math.PI / 2, floor: 0, lift: STOOL },
  { x: -40, z: -120.8, ry: -Math.PI / 2, floor: 0, lift: STOOL }, { x: -40, z: -117.5, ry: -Math.PI / 2, floor: 0, lift: STOOL },
  { x: -40, z: -114.2, ry: -Math.PI / 2, floor: 0, lift: STOOL },
  // Dive bar booths (benches flank the table).
  { x: -15.4, z: -136, ry: Math.PI / 2, floor: 0, lift: BOOTH }, { x: -12.6, z: -136, ry: -Math.PI / 2, floor: 0, lift: BOOTH },
  { x: -15.4, z: -120, ry: Math.PI / 2, floor: 0, lift: BOOTH }, { x: -12.6, z: -120, ry: -Math.PI / 2, floor: 0, lift: BOOTH },
  { x: -15.4, z: -104, ry: Math.PI / 2, floor: 0, lift: BOOTH }, { x: -12.6, z: -104, ry: -Math.PI / 2, floor: 0, lift: BOOTH },
  // Strip club VIP booths (couches facing the stage at x=27).
  { x: 13.4, z: -132, ry: Math.PI / 2, floor: 0, lift: COUCH }, { x: 13.4, z: -118, ry: Math.PI / 2, floor: 0, lift: COUCH },
  { x: 13.4, z: -104, ry: Math.PI / 2, floor: 0, lift: COUCH }, { x: 41.6, z: -120, ry: -Math.PI / 2, floor: 0, lift: COUCH },
  { x: 41.6, z: -106, ry: -Math.PI / 2, floor: 0, lift: COUCH },
  // Strip club lounge couches (side, facing the stage) + cocktail-table chairs.
  { x: 17, z: -110, ry: Math.PI / 2, floor: 0, lift: COUCH }, { x: 38, z: -110, ry: -Math.PI / 2, floor: 0, lift: COUCH },
  { x: 21.9, z: -112, ry: Math.PI / 2, floor: 0, lift: CHAIR }, { x: 24.1, z: -112, ry: -Math.PI / 2, floor: 0, lift: CHAIR },
  { x: 29.9, z: -112, ry: Math.PI / 2, floor: 0, lift: CHAIR }, { x: 32.1, z: -112, ry: -Math.PI / 2, floor: 0, lift: CHAIR },
  // Private-room spectator couches (face -z toward the act). Sitting here puts you in
  // the room → you can tip the performer + drop canned comments. Match decor.buildStrip.
  { x: 18, z: -117.3, ry: Math.PI, floor: 0, lift: COUCH }, { x: 37, z: -117.3, ry: Math.PI, floor: 0, lift: COUCH },
  // Roaming-stripper lap-dance seats — sit here, the roamer dances on you. Match
  // decor.buildRoamerSeats. Sidewalk benches (north face -z, south faces +z):
  { x: -22, z: -64, ry: Math.PI, floor: 0, lift: COUCH }, { x: 22, z: -64, ry: Math.PI, floor: 0, lift: COUCH },
  { x: 40, z: -64, ry: Math.PI, floor: 0, lift: COUCH }, { x: -38, z: -92, ry: 0, floor: 0, lift: COUCH },
  // One chair per casino floor near its roamer; floor-2 is the VIP couch (full-sex act).
  // Floor 0's chair sits by the entrance east wall, out of the front-door walkway.
  { x: 20, z: -26, ry: -Math.PI / 2, floor: 0, lift: CHAIR },
  { x: 0, z: -29, ry: 0, floor: 1, lift: CHAIR, y: 9 },
  { x: 0, z: -29, ry: Math.PI, floor: 2, lift: COUCH, y: 18 },
  { x: 0, z: 0, ry: 0, floor: 3, lift: CHAIR, y: 27 },
  // The Starlite theater — the two flat front seating rows (face the screen, +z) +
  // concession-bar stools (face the counter, -x). Match decor.buildStrip.
  ...[-72, -69.8, -67.6, -65.4, -56.6, -54.4, -52.2, -50].flatMap((sx) => [
    { x: sx, z: -15, ry: 0, floor: 0, lift: CHAIR },
    { x: sx, z: -18, ry: 0, floor: 0, lift: CHAIR },
  ]),
  { x: -68.6, z: -44, ry: -Math.PI / 2, floor: 0, lift: STOOL },
  { x: -68.6, z: -47, ry: -Math.PI / 2, floor: 0, lift: STOOL },
  { x: -68.6, z: -50, ry: -Math.PI / 2, floor: 0, lift: STOOL },
  // The Nugget — a stool at every slot cabinet (both floors, height-gated).
  ...nuggetSeats(),
];

export const BAR_ZONES: { x: number; z: number; floor: number; strip?: boolean }[] = [
  { x: 0, z: 32, floor: 0 },   // ground-floor Sky Bar counter
  { x: -8, z: 33, floor: 1 },  // floor-2 Sky Lounge bar counter
  { x: -8, z: 33, floor: 2 },  // floor-3 Penthouse Bar counter
  { x: 0, z: 29, floor: 3 },   // rooftop bar counter
  { x: 57, z: 5, floor: 0 },   // nightclub bars (one per club level)
  { x: 57, z: 5, floor: 1 },
  { x: 57, z: 5, floor: 2 },
  { x: 57, z: 5, floor: 3 },
  { x: -39, z: -124, floor: 0, strip: true }, // dive bar (The Rusty Anchor) counter — player orders here; not a waitress target
  { x: 41, z: -140, floor: 0, strip: true },  // strip club (Sapphire) bar — order drinks from the nude male bartender
  { x: -70, z: -47, floor: 0, strip: true }, // movie theater (The Starlite) concession stand + bar
];

// Strip-building interiors (NOT global ROOMS) — used only to clamp the third-person
// camera inside the building so it can't clip out through the walls. `ceil` is the
// building height.
// Fire-alarm zones: each building's own system. A strobe/pull is assigned to a zone
// by world position; pulling in a zone flashes only THAT zone's strobes. Bounds run a
// little past each front so the exterior door strobe is captured. First match wins;
// anything not in a strip building falls back to "casino".
const ALARM_ZONES: { id: string; minX: number; maxX: number; minZ: number; maxZ: number }[] = [
  { id: "dive",     minX: -45, maxX: -10, minZ: -147, maxZ: -94 },
  { id: "sapphire", minX: 10,  maxX: 45,  minZ: -147, maxZ: -94 },
  { id: "nugget",   minX: 47,  maxX: 83,  minZ: -175, maxZ: -94 },
  { id: "apex",     minX: 83,  maxX: 157, minZ: -269, maxZ: -94 },
  { id: "starlite", minX: -75, maxX: -47, minZ: -62,  maxZ: -9 },
  { id: "bank",     minX: -65, maxX: -45, minZ: -120, maxZ: -94 },
];

// The strip club's two back private rooms (built in decor.ts buildStrip). A leading
// stripper walks the waypoints approach → door → inside so she funnels THROUGH the
// doorway gap instead of beelining into a wall (door at the room's side-wall gap).
// stage = a clear OPEN-FLOOR point lined up with the door lane (so the first leg never
// crosses furniture/walls), then approach → door → inside walks straight down the doorway
// centreline. Leaders move noClip through these so they glide through the gap, never wedge.
export const STRIP_PRIVATE_ROOMS: { stage: { x: number; z: number }; approach: { x: number; z: number }; door: { x: number; z: number }; inside: { x: number; z: number } }[] = [
  { stage: { x: 22, z: -113 }, approach: { x: 22, z: -121.5 }, door: { x: 21, z: -121.5 }, inside: { x: 15, z: -121.5 } }, // west room (door in east wall x21)
  { stage: { x: 33, z: -113 }, approach: { x: 33, z: -121.5 }, door: { x: 34, z: -121.5 }, inside: { x: 40, z: -121.5 } }, // east room (door in west wall x34)
  // [2] = floor-2 Penthouse VIP couch (no walked-to room — the roam_vip act happens in
  //       place). All points sit at the couch; only `inside` is used (lead is skipped).
  { stage: { x: 0, z: -29 }, approach: { x: 0, z: -29 }, door: { x: 0, z: -29 }, inside: { x: 0, z: -29 } },
];
export const STRIP_VIP_ROOM = 2; // STRIP_PRIVATE_ROOMS / STRIP_ROOM_SEATS index for the floor-2 VIP couch
// Player couch inside each private room (faces the door), used for the female hookup/BJ
// sequence. Matches the makeCouch placed in decor.buildStrip. Indices align with the rooms.
export const STRIP_ROOM_SEATS: SeatPoint[] = [
  { x: 14.5, z: -121.5, ry: Math.PI / 2, floor: 0, lift: COUCH },   // west room couch (faces +x door)
  { x: 40.5, z: -121.5, ry: -Math.PI / 2, floor: 0, lift: COUCH },  // east room couch (faces -x door)
  { x: 0, z: -29, ry: Math.PI, floor: 2, lift: COUCH, y: 18 },      // [2] floor-2 VIP couch (faces -z; matches decor.buildRoamerSeats)
];
// Freestyle styles cycled across the roaming strippers so no two dance alike.
export const STRIPPER_IDLE_STYLES: DanceStyle[] = ["sway", "hips", "hype", "floor"];
// Rhythm-timed vocalisations during the intimate acts (replace the NPC's speech bubble).
export const RIDE_MOANS = ["Mmm~ 😩", "Ahh~ 💕", "Yes~ 😫", "Ohh~ 😍", "Right there~ 🥵", "Don't stop~ 😩"];
export const BJ_MOANS = ["Mmmf~ 😋", "*slurp* 💦", "Mmm~ 😩", "*gulp* 😳"];
export const STUD_GRUNTS = ["Mmm yeah~ 😤", "Ohh~ 😩", "Take it~ 😈", "So good~ 🥵"];
export const CLIMAX_F = ["Ahhh~ 💦😳", "Mmm yes~ 😩💕", "Ohhhh~ 😫", "Right there~ 🥵💦"]; // receiver climax
export const CLIMAX_M = ["Ahh fuck~ 😩💦", "Take it~ 😈", "Ohhhh~ 😤", "Here it comes~ 😩"]; // stud climax
export const AFTERGLOW = ["Mmm… 😌💕", "That was fun 😏", "Good boy 😏", "Come back soon 😘", "Whew~ 🥵"];
export const LAP_LINES = ["You like that, baby? 😏", "Mmm, I can feel you 😘", "Just relax for me 💋", "Someone's excited 😈", "Enjoying the view? 🔥"]; // teasing mid lap-dance
export const LEAD_LINES = ["Almost there 😏", "You're gonna love this 🔥", "Right this way, baby 💕", "I've been waiting for this 😘"]; // walking to the back
export const UNDRESS_LINES = ["Let me peel these off you 😏", "These have to go 🔥", "Mmm, let's get comfortable 😈"];
export const WATCH_LINES = ["🔥🔥", "Damn! 😳", "Get it! 😈", "Woooo! 🙌", "👀👀", "Lucky guy! 😏", "Yeahhh! 🥵"]; // crowd gawking at a show
export const CLEANUP_LINES = ["Let me clean up 🧻", "Messy boy 😏", "All over me 😳💦", "*wipes off* 😌", "Mmm, what a mess 😈"]; // post-act wipe beat

// Shared (cartoonish, low-poly) particle assets for the male "spill mess" FX — tagged
// so disposeGroup leaves them alive across re-entries.
export const SPILL_GEO = new THREE.SphereGeometry(0.05, 6, 5); SPILL_GEO.userData.shared = true;
export const SPILL_MAT = new THREE.MeshStandardMaterial({ color: 0xf3f0e6, roughness: 0.4, emissive: 0x222018, emissiveIntensity: 0.3 }); SPILL_MAT.userData.shared = true;
// Shared pee-droplet assets (small, translucent yellow).
export const PEE_GEO = new THREE.SphereGeometry(0.033, 6, 5); PEE_GEO.userData.shared = true;
export const PEE_MAT = new THREE.MeshStandardMaterial({ color: 0xf6e96a, roughness: 0.25, transparent: true, opacity: 0.85, emissive: 0x3a3208, emissiveIntensity: 0.3 }); PEE_MAT.userData.shared = true;
// Continuous pee stream: a unit-length cylinder (scaled to reach the bowl each frame) drawn
// ON TOP (depthTest off) so neither the thighs nor the toilet bowl can hide it — the sparse
// droplet spray alone kept getting occluded from the look-down POV. Bright + emissive.
export const PEE_STREAM_GEO = new THREE.CylinderGeometry(0.016, 0.012, 1, 7, 1, true); PEE_STREAM_GEO.userData.shared = true;
export const PEE_STREAM_MAT = new THREE.MeshBasicMaterial({ color: 0xfff04a, transparent: true, opacity: 0.92, depthTest: false, depthWrite: false, side: THREE.DoubleSide }); PEE_STREAM_MAT.userData.shared = true;
export const PEE_UP = new THREE.Vector3(0, 1, 0); // cylinder's default axis, for orienting the stream
// Shared "bill rain" assets — flat green banknotes that flutter down when a private-room
// spectator tips the performer (tagged so disposeGroup keeps them alive across bursts).
export const BILL_GEO = new THREE.PlaneGeometry(0.26, 0.12); BILL_GEO.userData.shared = true;
export const BILL_MAT = new THREE.MeshStandardMaterial({ color: 0x6fbf73, roughness: 0.7, side: THREE.DoubleSide, emissive: 0x1f3a22, emissiveIntensity: 0.25 }); BILL_MAT.userData.shared = true;

// Distance from (px,pz) to an AABB (0 if inside). Used for alarm-audio falloff.
function distToBox(px: number, pz: number, minX: number, minZ: number, maxX: number, maxZ: number): number {
  const dx = Math.max(minX - px, 0, px - maxX);
  const dz = Math.max(minZ - pz, 0, pz - maxZ);
  return Math.hypot(dx, dz);
}
// Does the segment (ax,az)→(bx,bz) cross the AABB? Liang-Barsky in the x-z plane.
export function segHitsBox(ax: number, az: number, bx: number, bz: number, minX: number, minZ: number, maxX: number, maxZ: number): boolean {
  const dx = bx - ax, dz = bz - az;
  let t0 = 0, t1 = 1;
  const edges: [number, number][] = [[-dx, ax - minX], [dx, maxX - ax], [-dz, az - minZ], [dz, maxZ - az]];
  for (const [p, q] of edges) {
    if (p === 0) { if (q < 0) return false; }
    else { const t = q / p; if (p < 0) { if (t > t1) return false; if (t > t0) t0 = t; } else { if (t < t0) return false; if (t < t1) t1 = t; } }
  }
  return t0 <= t1;
}

export const STRIP_CAM_ROOMS: { minX: number; maxX: number; minZ: number; maxZ: number; ceil: number }[] = [
  { minX: -44, maxX: -11, minZ: -146, maxZ: -99, ceil: 6.5 },  // dive bar
  { minX: 11, maxX: 44, minZ: -146, maxZ: -99, ceil: 8 },       // strip club (Sapphire)
  { minX: 48, maxX: 82, minZ: -174, maxZ: -99, ceil: 14 },      // The Nugget (deep, 2-floor)
  { minX: 84, maxX: 156, minZ: -268, maxZ: -99, ceil: 18 },     // Apex Karting (3-level hall)
  { minX: -74, maxX: -48, minZ: -60, maxZ: -10, ceil: 9 },      // The Starlite movie theater (north side, west of the casino)
  { minX: -64, maxX: -46, minZ: -119, maxZ: -99, ceil: 7 },     // corner bank
];
const VICE_RANGE = 4.2;

/** A tiny environment scene for the PBR reflections that matches the casino: a
 *  dark room with a couple of soft warm overhead fixtures and coloured neon
 *  strips, so chrome/marble/glass reflect warm + neon glints instead of a
 *  mismatched photo-studio softbox. PMREM-blurred into a soft env map. */
/** Night-sky environment for the street, courtyard and rooftop.
 *
 *  Cooler and dimmer than the interior: a dark blue dome overhead, a faint
 *  ground bounce off the lit tarmac, and the strip's neon coming in low and
 *  sideways rather than from warm fixtures above. Reflections outdoors were
 *  picking up the casino's warm ceiling lamps, which read as wrong the moment
 *  you stepped out onto the plaza. */
function buildNightEnv(): THREE.Scene {
  const env = new THREE.Scene();
  env.background = new THREE.Color(0x05060d);
  const lamp = (hex: number, mul: number, x: number, y: number, z: number, w: number, h: number) => {
    const mat = new THREE.MeshBasicMaterial({ color: new THREE.Color(hex).multiplyScalar(mul), side: THREE.DoubleSide });
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
    m.position.set(x, y, z); m.lookAt(0, y, 0);
    env.add(m);
  };
  // Cool sky dome overhead — the dominant fill outdoors.
  lamp(0x2a3a5c, 0.5, 0, 12, 0, 30, 30);
  // Strip neon, low and to the sides.
  lamp(0xff2bd0, 0.55, -9, 2, 0, 1.2, 5);   // pink
  lamp(0x2bd0ff, 0.55, 9, 2, 0, 1.2, 5);    // cyan
  lamp(0xffb347, 0.45, 0, 2, -9, 5, 1.2);   // warm marquee
  // Sodium-lamp bounce off the road.
  lamp(0x241c10, 1.0, 0, -3, 0, 20, 20);
  return env;
}

/** Anime mode's outdoor environment: a warm dusk instead of a cold 2am.
 *
 *  Reflections are where a re-skin usually gives itself away — repaint the world
 *  pink and every chrome fitting still mirrors a blue night, so the props look
 *  pasted on. This puts a rose sky overhead, blossom bounce coming in sideways,
 *  and paper-lantern warmth low, so the same chrome picks up the new palette. */
function buildAnimeNightEnv(): THREE.Scene {
  const env = new THREE.Scene();
  env.background = new THREE.Color(0x1a1226);
  const lamp = (hex: number, mul: number, x: number, y: number, z: number, w: number, h: number) => {
    const mat = new THREE.MeshBasicMaterial({ color: new THREE.Color(hex).multiplyScalar(mul), side: THREE.DoubleSide });
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
    m.position.set(x, y, z); m.lookAt(0, y, 0);
    env.add(m);
  };
  // Rose-dusk sky dome — brighter than the vegas night, because a painted sky is.
  lamp(0x6b4a7a, 0.75, 0, 12, 0, 30, 30);
  // Blossom bounce from the tree line on both sides.
  lamp(0xffb6d4, 0.5, -9, 3, 0, 1.4, 6);
  lamp(0xffc2d8, 0.5, 9, 3, 0, 1.4, 6);
  // Paper lanterns, low and warm — the street's real light source here.
  lamp(0xffb45c, 0.7, 0, 1.5, -9, 6, 1.2);
  lamp(0xff7a4a, 0.5, 0, 1.5, 9, 6, 1.2);
  // Warm ground bounce off wet-looking pavement.
  lamp(0x3a2418, 1.0, 0, -3, 0, 20, 20);
  return env;
}

function buildCasinoEnv(): THREE.Scene {
  const env = new THREE.Scene();
  env.background = new THREE.Color(0x0a0a14); // dark base ambient
  const lamp = (hex: number, mul: number, x: number, y: number, z: number, w: number, h: number) => {
    const mat = new THREE.MeshBasicMaterial({ color: new THREE.Color(hex).multiplyScalar(mul), side: THREE.DoubleSide });
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
    m.position.set(x, y, z); m.lookAt(0, y, 0);
    env.add(m);
  };
  // Soft, small warm overhead fixtures (dim + broad — no harsh single source).
  lamp(0xffcf9a, 0.7, -4, 7, -2, 3.5, 3.5);
  lamp(0xffcf9a, 0.7, 4, 7, 2, 3.5, 3.5);
  // Coloured neon strips around the "walls".
  lamp(0xff2bd0, 0.8, -9, 3, 0, 1.0, 6);  // pink
  lamp(0x2bd0ff, 0.8, 9, 3, 0, 1.0, 6);   // cyan
  lamp(0x8b5bff, 0.7, 0, 3, -9, 6, 1.0);  // purple
  lamp(0xffb347, 0.7, 0, 3, 9, 6, 1.0);   // warm gold
  // Faint dark warm floor bounce.
  lamp(0x241a14, 1.0, 0, -3, 0, 16, 16);
  return env;
}


/** The rooftop pool's water footprint. Extracted so the LOCAL player and every
 *  REMOTE player answer the question the same way — see poseSwim. */
export function inRooftopPool(x: number, z: number, floor: number): boolean {
  return floor === 3 && Math.abs(x) < 6.5 && Math.abs(z + 26) < 3.6;
}

/** Float an avatar prone on the pool surface with a paddle stroke, overriding
 *  whatever upright pose it was just given.
 *
 *  Shared by the local player and remotes. It used to be a method that read
 *  this.pos/this.bodyYaw directly, so it could only ever pose YOUR avatar —
 *  which meant everyone else in the pool stood bolt upright in the water while
 *  their own client showed them swimming. Exactly the same shape of bug as the
 *  kart riders who looked like they were sprinting the circuit: a pose the
 *  local player applies locally, never mirrored onto the people you can see. */
export function poseSwim(avatar: THREE.Object3D, phase: number, x: number, z: number, yaw: number): void {
  const surf = floorBaseY(3) + 0.74;
  avatar.position.set(x, surf + 0.1 + Math.sin(phase) * 0.05, z);
  avatar.rotation.order = "YXZ";
  avatar.rotation.set(1.45, yaw, 0); // prone, heading yaw
  const p = avatar.userData.parts as { leftArm: THREE.Object3D; rightArm: THREE.Object3D; leftLeg: THREE.Object3D; rightLeg: THREE.Object3D } | undefined;
  if (!p) return;
  const a = Math.sin(phase), b = Math.cos(phase * 1.3);
  p.leftArm.rotation.x = -1.9 - a * 0.5; p.rightArm.rotation.x = -1.9 - a * 0.5;   // overhead pull
  p.leftArm.rotation.z = 0.5 + Math.abs(a) * 0.6; p.rightArm.rotation.z = -0.5 - Math.abs(a) * 0.6;
  p.leftLeg.rotation.x = b * 0.45; p.rightLeg.rotation.x = -b * 0.45;              // flutter kick
}

class LabeledRenderPass extends RenderPass {
  private labelScene: THREE.Scene;
  constructor(scene: THREE.Scene, camera: THREE.Camera, labelScene: THREE.Scene) {
    super(scene, camera);
    this.labelScene = labelScene;
  }
  render(renderer: THREE.WebGLRenderer, writeBuffer: THREE.WebGLRenderTarget, readBuffer: THREE.WebGLRenderTarget, deltaTime: number, maskActive: boolean): void {
    super.render(renderer, writeBuffer, readBuffer, deltaTime, maskActive);
    // PERF: skip the whole overlay pass when every label/nametag/bubble is
    // culled (common indoors away from the strip banks with no remotes around).
    let anyVisible = false;
    for (const c of this.labelScene.children) if (c.visible) { anyVisible = true; break; }
    if (!anyVisible) return;
    renderer.setRenderTarget(this.renderToScreen ? null : readBuffer);
    const prev = renderer.autoClear; renderer.autoClear = false;
    renderer.render(this.labelScene, this.camera); // shares depth; not seen by GTAO
    renderer.autoClear = prev;
  }
}


/** The casino world engine.
 *
 *  Members are PACKAGE-INTERNAL, not public API. They carry no `private` marker
 *  because the per-system modules in scene/systems/ are written as free functions
 *  over this class — `stepTraffic(sc, dt)` rather than a method — which is what
 *  lets a 6.4k-line class be split at all without threading a hand-written
 *  context object through 233 methods. Nothing outside scene/ should touch
 *  anything here that isn't part of the documented surface (applySnapshot,
 *  applyQuality, dispose, the getter and setter accessors, and the input entry
 *  points).
 */
export class CasinoScene {
  renderer: THREE.WebGLRenderer;
  composer: EffectComposer;
  gtao!: GTAOPass;
  /** Depth written by the beauty pass, shared with GTAO (see attachSceneDepth). */
  sceneDepth!: THREE.DepthTexture;
  scene = new THREE.Scene();
  // Overlay scene for label/sign sprites — rendered into the main depth buffer
  // but excluded from GTAO so the AO doesn't blacken their transparent quads.
  labelScene = new THREE.Scene();
  camera: THREE.PerspectiveCamera;
  // Not THREE.Clock — see FrameClock. Its getElapsedTime() mutates the clock,
  // and we read elapsed time ~70 times a frame.
  clock = new FrameClock();
  container: HTMLElement;
  opts: SceneOpts;

  // Local player state. Spawn in the courtyard out front of the casino (faces +Z
  // toward the entrance). Reused on respawn after getting run over.
  pos = new THREE.Vector3(0, 0, -54);
  yaw = 0; // camera yaw (mouse drag); 0 looks toward +Z
  pitch = 0; // camera pitch (vertical drag); 0 = default downward framing
  bodyYaw = 0; // avatar body facing; swings toward travel direction
  avatar: THREE.Group;
  look: AvatarLook;
  playingStation: string | null = null;
  moving = false;
  phase = 0;
  // Walk-feel state: which half-stride we last played a footstep on, whether the
  // feet are currently on a stair ramp (for surface choice), and the smoothed
  // body lean (forward by speed, banked into turns) tracked across frames.
  lastStepCycle = 0;
  onStair = false;
  leanPitch = 0;
  leanRoll = 0;
  prevBodyYaw = 0;
  // Which building level the player is on, and their sampled walking-surface
  // height. Driven by the stair ramps + elevator platforms (surfaces.ts).
  currentFloor = 0;
  posY = 0;
  // Floor-tagged point lights. In this forward-rendered scene every visible
  // light is evaluated on every fragment, so we keep only the player's floor
  // (± 1, for atrium/void bleed) lit and switch the rest off — the rest are
  // out of view anyway. Recomputed only on floor change (see cullFloorLights).
  floorLights: { l: THREE.PointLight; f: number }[] = [];
  roomLights: { l: THREE.PointLight; f: number; wx: number; wy: number; wz: number; d2: number }[] = []; // ceiling pools, driven into the fixed pool below
  // Fixed-size pool of "live" room lights. The real ceiling pools above are kept
  // permanently invisible; each cull tick we copy the K nearest into this pool and
  // zero the rest. The pool lights are ALWAYS visible, so the scene's point-light
  // count never changes as you walk — which is what stops three.js from recompiling
  // every lit material's shader program (the walk-stutter "things load in" cause).
  roomLightPool: THREE.PointLight[] = [];
  readonly ROOM_POOL_SIZE = 8;
  envTex: THREE.Texture | null = null;      // the ACTIVE env map (toggled by the reflection level)
  envInterior: THREE.Texture | null = null; // warm casino interior
  envNight: THREE.Texture | null = null;    // cool night sky, for outdoors
  outdoors = false;                         // which env is currently applied
  lightCullT = 0;
  cullDetail: { o: THREE.Object3D; wx: number; wz: number }[] = []; // static decor avatars, distance-culled (lots of un-merged draws)
  detailLabels: { sp: THREE.Sprite; x: number; z: number; y: number }[] = []; // dense strip-bank name labels, shown only when near
  quality: QualitySettings = DEFAULT_QUALITY;
  bloomPass!: UnrealBloomPass;  // toggled by quality.bloom
  smaaPass!: SMAAPass;          // toggled by quality.smaa
  motes!: DustMotes;            // toggled by quality.motes
  /** Anime mode's falling blossom. Null in vegas mode — the cloud isn't built at
   *  all rather than built-and-hidden, so the style costs nothing when it's off. */
  petals: PetalFall | null = null;
  /** Cached getWorldStyle() === "anime". The style cannot change under a live
   *  scene, so reading the module getter per frame would be pure overhead. */
  animeStyle = false;
  keyLight!: THREE.DirectionalLight; // sole shadow caster; toggled by quality.shadows
  // The key light's aim point, tracked to the player by updateShadowFrustum().
  shadowTarget = new THREE.Object3D();
  shadowCentre = new THREE.Vector3(); // scratch — no per-frame allocation
  decorCull = 55;     // current decor-avatar cull distance (world units)
  shadowT = 0;        // time since the last shadow-map re-render (throttled pass)
  renderScale = 1.5;  // current internal pixel ratio (dynamic-resolution target)
  dtEMA = 1 / 60;     // smoothed frame time
  dynResT = 0;
  dynResCooldown = 0; // settle window after a scale change (avoid realloc thrash)
  litFloor = -99;
  winReactAt = 0; // next clock time a crowd "win" cheer can fire
  swimPhase = 0;  // stroke cycle while in the rooftop pool
  camCx = 0; camCz = 0;            // smoothed camera orbit centre
  camRoom: ReturnType<typeof roomAt> = null; // sticky room for the camera clamp
  // Eased camera-clamp box. The clamp TARGET comes from the current room (or strip
  // building), but the applied bounds glide toward it — switching rooms through a
  // doorway used to teleport the clamp box (new walls + a new ceiling height) and
  // the camera visibly lurched to satisfy it.
  camBounds: { minX: number; maxX: number; minZ: number; maxZ: number; ceilY: number } | null = null;
  fireworks: { pts: THREE.Points; vel: Float32Array; origin: THREE.Vector3; t: number; nextAt: number; mat: THREE.PointsMaterial }[] = [];
  fwT = 0;
  // Fire-pit flames + their light, flickered each frame (tagged in decor.ts).
  fires: { flames: THREE.Object3D[]; light: THREE.PointLight; baseI: number; phase: number }[] = [];
  fountains: { jets: THREE.Object3D[]; water: THREE.MeshStandardMaterial[]; light: THREE.PointLight; baseI: number; phase: number }[] = [];
  fountainT = 0;
  signalHeads: { group: string; lamps: Record<string, THREE.Mesh> }[] = [];
  pedSignals: { crossing: "blvd" | "cross"; x: number; z: number; walking: boolean; apply: (state: "walk" | "flash" | "dont", count: number, flashOn: boolean) => void }[] = [];
  trafficT = 0;
  uiTick = 0; // staggers the ~10 Hz proximity/UI prompt checks
  npcTick = 0; // staggers the quarter-rate off-floor NPC ticks
  trafficStateScratch: Record<string, string> = { ebThru: "red", ebLeft: "red", wbThru: "red", ssLeft: "red", ssRight: "red" };
  camDesired = new THREE.Vector3(); // updateCamera scratch (GC-free)
  // Server-authoritative signal clock: the latest traffic_t from a snapshot + the local
  // clock time it arrived, so stepTraffic re-derives trafficT each frame from the SERVER
  // cycle (lamps + crossings match everyone). null until the first snapshot → local fallback.
  trafficBaseT: number | null = null;
  trafficBaseAt = 0;
  // Per-movement go state from the signal phase machine.
  ebGo = false; wbGo = false; ssLeftGo = false; ssRightGo = false;
  ebLeftProtected = false; ebLeftPermissive = false;
  cars: NpcCar[] = [];
  fireT = 0;
  // When set, the camera frames this table from a fixed overhead angle (in-world
  // games) instead of orbiting the player.
  tableFocus: { x: number; z: number; floor: number; zoom: number; ry: number } | null = null;
  elevators: ElevRT[] = [];
  ridingElevator = -1; // index of the elevator the player is on, -1 = none
  elevatorUiKey = "";  // last elevator-UI state sent to React (fire on change)
  uiElevator = -1;     // index of the elevator the call/floor UI controls
  sitting: SeatPoint | null = null; // seat the player is resting in, if any
  nearSeat = false;
  // Interactive doors: bathrooms auto-swing on approach; others are propped open
  // and grab-to-toggle (F). `target` is the angle each door is easing toward.
  doors: { h: DoorHandle; target: number }[] = [];
  stripDoors: StripDoorHandle[] = []; // sliding glass storefront doors on the strip
  // Jump physics: feetY is the live foot height (can be airborne); vy is vertical
  // velocity; grounded gates the next jump. You can hop onto half-walls.
  feetY = 0;
  vy = 0;
  grounded = true;
  // Horizontal velocity (world units/sec). Eased toward the input target each
  // frame for light momentum, then used to drive the collide-and-slide move.
  vel = { x: 0, z: 0 };

  // Input.
  keys = new Set<string>();
  joy = { x: 0, y: 0 };
  dragId: number | null = null;
  lastDragX = 0;
  lastDragY = 0;

  // World.
  boxColliders: AABB[] = [];
  remotes = new Map<string, RemoteRec>();
  npcs: Npc[] = [];
  nearId: string | null = null;
  // Exterior-door trigger zones (just inside each exterior doorway). Walking in
  // raises the leave-the-casino confirmation. Latched so it fires once per entry.
  exitZones: AABB[] = [];
  inExitZone = false;
  dealerNpc?: Npc;            // the roaming drug dealer
  nearViceKind: "bar" | "dealer" | null = null;
  nearCashier = false;
  // Interactive strippers: the female currently propositioning the local player (one
  // at a time), plus the male stripper the player is standing next to (E to request).
  activeStripperOffer: Npc | null = null;
  // The ONE stripper currently engaged with the local player (approaching / offering /
  // dancing / leading). While set, no other stripper approaches — single approacher.
  engagedStripper: Npc | null = null;
  nearStripperNpc: Npc | null = null;
  nearStripperFlag = false;
  // ── Proximity chat: your own speech balloon (remotes reuse commentSprite) ─
  localChatSprite?: THREE.Sprite;
  localChatUntil = 0;
  // ── Elevator live-floor screens + travel dings ────────────────────────────
  liftScreens: { el: number; mat: THREE.MeshBasicMaterial }[] = [];
  liftLive: number[] = [];        // per elevator: floor the cab is nearest
  liftPrevPhase: string[] = [];
  dingCtx: AudioContext | null = null;


  // ── Apex go-karts (drivable pit karts; see karting.ts) ───────────────────
  kartSim: KartSim | null = null;
  // Tyre smoke / skid marks / rail sparks. Built lazily on the first ride, kept
  // across dismounts (reset, not rebuilt) so remounting doesn't churn buffers.
  kartFx: KartFx | null = null;
  kartMesh: THREE.Group | null = null; // the pit kart we're riding
  kartIdx = -1;
  nearKartIdx = -1;                    // pit kart in mount range (-1 = none)
  nearKartDesk = false;                // standing at Apex reception, which also rents karts
  kartHudAt = 0;
  kartInputScratch = { up: false, down: false, left: false, right: false, drift: false };
  kartBestMs: number | null = (() => {
    try { const v = localStorage.getItem("ce-kart-best"); return v ? Number(v) : null; } catch { return null; }
  })();
  // Best-lap ghost: recorded frames [tMs,x,z,y,yaw] replayed as a hologram
  // kart racing alongside you (solo laps only — hidden during MP races).
  ghostMesh: THREE.Group | null = null;
  ghostFrames: [number, number, number, number, number][] | null = null;
  ghostLoaded = false;
  ghostPtr = 0;
  // ── Shared stripper roster (server-synced) ──────────────────────────────
  myPid = "";                                   // our floor pid (from snapshots)
  lastRoster = new Map<string, StripperRec>();  // sid → latest server record
  roamers = new Map<string, RoamerRec>();       // sid → server-driven roaming stripper avatar
  engagedSid: string | null = null;             // stripper we've claimed on the server
  engagedRoamerSid: string | null = null;       // roamer we've promoted to a local act NPC (PR6)
  pendingRoamerSid: string | null = null;       // roamer we've claimed, awaiting the server verdict
  nearRoamerSid: string | null = null;          // nearest engageable roamer (E to engage)
  nearRoamerFlag = false;
  localStripRoom: number | null = null;         // room the local player is inside
  actPhase = 0;                                  // 0..1 grind/thrust clock for the local act
  billBursts: { group: THREE.Group; bills: THREE.Mesh[]; vy: number[]; vr: number[]; until: number }[] = [];
  // Active "spill mess" ejaculate particle burst (male stripper finale), or null.
  spillFx: { group: THREE.Group; parts: { m: THREE.Mesh; vx: number; vy: number; vz: number }[]; until: number } | null = null;
  // Fire-alarm system: every strobe lens (flashed during an alarm), every pull
  // station's floor position, the clock time the current alarm ends, and the
  // latched proximity/active flags so we only fire callbacks / reset on change.
  alarmLenses: THREE.Mesh[] = [];
  alarmPulls: { x: number; z: number; floor: number; y?: number }[] = [];
  // Animated slot machines: spinning reel drums + chase-light marquee bulbs.
  machines: { drums: THREE.Object3D[]; bulbs: THREE.Mesh[]; phase: number; sid?: string; floor?: number }[] = [];
  neonSigns: { sp: THREE.Sprite; phase: number }[] = [];
  bathrooms: BathroomHandles = { stalls: [], sinks: [], dryers: [], towels: [], trash: [], stripRooms: [] };
  nearBathroom: BathroomNear | null = null;
  // An in-progress bathroom activity locks the avatar at a spot for a few seconds
  // (use a stall / wash hands / dry hands). Movement input cancels it early.
  activity: { kind: "stall" | "sink" | "dryer"; until: number; graceUntil: number; x: number; z: number; ry: number; stallIdx: number; sinkIdx: number; bowlX: number; bowlZ: number } | null = null;
  peePenis?: THREE.Object3D;   // temp soft penis added while a male uses a stall (pee)
  peeRestore?: { mesh: THREE.Mesh; mat: THREE.Material | THREE.Material[] }[]; // originals to put back (no rebuild)
  peeFx?: { group: THREE.Group; parts: { m: THREE.Mesh; vx: number; vy: number; vz: number; life: number }[]; stream?: THREE.Mesh } | null;
  peeCam = false;              // look down at the avatar's own crotch while peeing
  dryerFx: { group: THREE.Group; until: number } | null = null;
  // Paper-towel toss: aim the crumpled ball with the mouse (lateral) + scroll
  // (power), preview the arc, then click to throw it at the bin.
  toss: {
    phase: "hold" | "flying";
    ball: THREE.Group;
    preview: THREE.Group;          // dotted trajectory + landing reticle (aim mode)
    binX: number; binZ: number; rimY: number;
    handX: number; handZ: number; ry: number;
    aimYaw: number; power: number; // current aim offset (rad) + power (0..1)
    graceUntil: number;
    t: number; from: THREE.Vector3; to: THREE.Vector3; arc: number; swish: boolean;
  } | null = null;
  alarmZones = new Map<string, number>(); // zone id → clock time its alarm ends
  originAlarmZone: string | null = null;   // zone WE pulled (broadcast to others)
  originAlarmUntil = 0;
  alarmWasActive = false;
  alarmAudible = false; // player is within audio range of an active alarm
  nearAlarm = false;
  tableCards: THREE.Object3D[] = []; // in-world card meshes + labels on a felt
  // Active in-world roulette spin: the wheel group + a 4s ease-out animation that
  // lands the winning pocket and the ball together at the +z pointer.
  roulette: { group: THREE.Group; disc: THREE.Object3D; ballPivot: THREE.Object3D; dispose: () => void; t: number; dur: number; discTo: number; ballTo: number } | null = null;
  // Animated one-shot table props for in-world games (craps dice / coin flip),
  // each with a per-frame stepper. Cleared on a new roll and when leaving the table.
  tableAnims: { group: THREE.Group; step: (dt: number) => void; dispose: () => void }[] = [];
  // One-shot drink/smoke gesture on the local avatar.
  viceGesture: { type: "drink" | "drug"; until: number } | null = null;
  emote: { id: string; until: number } | null = null; // active ~6s emote
  viceProp?: THREE.Object3D;  // mug / cigarette held during the gesture
  vicePuff?: THREE.Mesh;       // rising smoke puff (drug only)

  disposed = false;
  ro?: ResizeObserver;
  // Deferred scene-touching timeouts (e.g. the toss ball settling in the bin) —
  // tracked so dispose() can cancel any still-pending and not fire on a torn-down scene.
  pendingTimers = new Set<number>();
  pbrIdleOff: (() => void) | null = null; // unsubscribe for onPbrStreamIdle

  // Substance FX state
  substanceFxClass = "";   // active CSS class on the canvas container
  reduceSubstanceFx = false;
  currentDance: string | null = null; // dance style id for pose broadcast

  // Nightclub state
  beatPhase = 0;
  nightclubBpm = 128;
  currentRoomId: string | null = null;
  discoTiles: DiscoTile[] = [];
  spotlightCones: THREE.Mesh[] = [];
  dancerNpcs: Array<{ group: THREE.Group; phase: number; danceId: string }> = [];
  stripperDancers: Dancer[] = []; // articulated strip-club dancers (shared avatar rig)
  // The nude male bartender — roams + occasionally dances behind the strip-club bar.
  bartender?: {
    group: THREE.Group; jiggle?: THREE.Object3D[];
    pos: { x: number; z: number }; target: { x: number; z: number };
    ry: number; phase: number; moving: boolean; dancing: boolean;
    until: number; style: DanceStyle;
  };
  // Private-act state: the local male patron's member hardness (0..1) + his bare-skin jiggle
  // bits (when nude), and the male stripper's "inside" base pose. Drives stepJiggle on the
  // local avatar during a hookup/inside/bj so the patron goes hard + can spill.
  patronArousal = 0;        // eased current hardness
  patronArousalTarget = 0;  // 1 during an act, 0 otherwise (lingers ~18s on the way down)
  patronInsert = 0;         // 0..1 penetration depth → retracts his shaft (no clip-through)
  patronBulgeDepth = 0;     // 0..1 bulge on the PLAYER's body when the stripper is inside them
  cinemaZoom = 0;           // 0..1 cinematic camera push-in during an intimate act (decays each frame)
  cinemaShake = 0;          // 0..1 camera shake burst at the climax (decays each frame)
  actSpotlight: { x: number; z: number } | null = null; // an in-progress open-floor act nearby patrons gawk at
  nextWatchReact = 0;       // throttle for crowd reaction bubbles
  actCam: { x: number; z: number; baseY: number } | null = null; // frame the stripper's whole body during an act
  beingLed: { sx: number; sz: number; sry: number } | null = null; // auto-walked alongside a stripper to the back room (hand in hand)
  actHype = 0;              // 0..1 crowd applause/tip meter during an open-floor show
  actHypeShown = false;     // whether the HUD meter is currently up
  localJiggle?: THREE.Object3D[];
  localClothedBulge?: THREE.Mesh; // the male pants bulge (grows with arousal when clothed)
  actAnchor: { x: number; z: number; ry: number } | null = null;
  // While set, the patron is held STANDING in place + posed for the male "inside" act
  // (front = facing the stripper; behind = turned around). Cleared by endInsideAct or moving.
  actLock: { x: number; z: number; ry: number; mode: "behind" | "kneel" | "doggy" | "knees" | "stand" | "ride" } | null = null;
  actGraceUntil = 0; // brief window after an act starts where leftover move-input can't cancel it

  constructor(container: HTMLElement, opts: SceneOpts) {
    this.container = container;
    this.opts = opts;
    this.look = normalizeLook(null);
    this.quality = opts.quality ?? DEFAULT_QUALITY;
    this.decorCull = this.quality.decorCull;

    const w = container.clientWidth, h = container.clientHeight;
    // No antialias: the scene is rendered through EffectComposer into a non-MSAA
    // HalfFloat target, so the renderer's MSAA backbuffer only covers the final
    // fullscreen-quad blit (nothing to smooth) — it costs memory/fill for nothing.
    this.renderer = new THREE.WebGLRenderer({ antialias: false, powerPreference: "high-performance" });
    this.renderScale = Math.min(window.devicePixelRatio || 1, this.quality.pixelRatioCap);
    this.renderer.setPixelRatio(this.renderScale);
    this.renderer.setSize(w, h);
    // Accumulate render stats across the composer's multiple passes (reset once per
    // frame in frame()) so getRenderStats() reports the whole frame's draw calls.
    this.renderer.info.autoReset = false;
    this.renderer.shadowMap.enabled = this.quality.shadows;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    // The only MOVING shadow caster is the local player (NPCs/decor avatars build
    // with shadows off), so don't re-render the whole shadow depth pass every
    // frame — frame() marks it dirty while the player moves + on a low-rate
    // heartbeat (covers doors/elevator drift). Big win when standing still.
    this.renderer.shadowMap.autoUpdate = false;
    this.renderer.shadowMap.needsUpdate = true;
    this.renderer.toneMapping = toneMappingFor(this.quality.toneMap);
    this.renderer.toneMappingExposure = this.exposureFor(this.quality.brightnessPct);
    // Prime the anisotropy clamp before anything builds a texture. Every builder
    // used to hardcode its own value with no clamp — see textureQuality.ts.
    setMaxAnisotropy(this.renderer.capabilities.getMaxAnisotropy());
    container.appendChild(this.renderer.domElement);

    // Style is fixed for the life of a scene (see worldStyle.ts): recolour the
    // shared material palette BEFORE anything builds with it, and cache the
    // answer so the frame loop isn't re-reading a module getter 60 times a
    // second.
    this.animeStyle = isAnime();
    applyStylePalette(getWorldStyle());

    // Anime mode is set at DUSK rather than 2am: a plum sky and a warmer, longer
    // fog, so the far end of the boulevard fades into haze instead of into black.
    // Both values also feed the outdoor petal fall, which needs to be visible
    // against the distance to read as blossom rather than as dust.
    const skyHex = this.animeStyle ? 0x2d1e33 : 0x070912;
    this.scene.background = new THREE.Color(skyHex);
    this.scene.fog = this.animeStyle
      ? new THREE.Fog(skyHex, 48, 104)
      : new THREE.Fog(skyHex, 40, 78);

    // PBR environment tuned to the casino (dark room + soft warm fixtures +
    // coloured neon), so reflections match the space instead of a photo studio.
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.envInterior = pmrem.fromScene(buildCasinoEnv(), ENV_BLUR_SIGMA).texture;
    this.envNight = pmrem.fromScene(this.animeStyle ? buildAnimeNightEnv() : buildNightEnv(), ENV_BLUR_SIGMA).texture;
    this.envTex = this.envInterior;
    this.scene.environment = this.envTex;
    pmrem.dispose();

    this.camera = new THREE.PerspectiveCamera(62, w / h, 0.1, 200);

    this.buildWorld(); // hoists label sprites into the overlay scene internally
    // Added AFTER buildWorld deliberately: it ends with freezeStaticMatrices(),
    // which clears matrixAutoUpdate on everything then in the scene. The mote
    // cloud is repositioned every frame, so being frozen would pin it at the
    // origin.
    this.motes = makeDustMotes();
    this.motes.setEnabled(this.quality.motes);
    this.scene.add(this.motes.points);
    // Falling blossom, anime mode only. Added here for the same reason as the
    // motes: freezeStaticMatrices() has already run, and a frozen petal cloud
    // would sit pinned at the origin. Visibility is driven per-frame by whether
    // the player is under the open sky.
    if (this.animeStyle) {
      this.petals = makePetalFall();
      this.scene.add(this.petals.points);
    }
    this.buildExitZones();
    this.avatar = this.makeLocalAvatar();
    this.scene.add(this.avatar);
    npcs.spawnNpcs(this);
    void stripclub.spawnStripperDancers(this); // realistic GLB club dancers, added once their models load

    // Post-processing: render → neon bloom → tone-map/sRGB output.
    this.composer = new EffectComposer(this.renderer);
    this.composer.setPixelRatio(this.renderScale);
    this.composer.setSize(w, h);
    this.composer.addPass(new LabeledRenderPass(this.scene, this.camera, this.labelScene));
    // Ground-truth ambient occlusion: soft contact shadows in crevices / under
    // furniture / where walls meet floors. Huge realism-per-cost. Applied to the
    // beauty BEFORE bloom so occluded pockets don't bloom. Conservative radius +
    // scale (tunable). Stored so resize can keep its targets in sync.
    // AO renders at HALF internal resolution (the composite bilinearly upsamples;
    // contact shadows are low-frequency so it's visually ~free) — full-res GTAO
    // was the single heaviest fullscreen pass in the fill-bound casino view. The
    // setSize wrapper keeps the half-res through composer resizes.
    this.gtao = new GTAOPass(this.scene, this.camera, Math.ceil(w / 2), Math.ceil(h / 2));
    const gtaoSetSize = this.gtao.setSize.bind(this.gtao);
    this.gtao.setSize = (ww: number, hh: number) => gtaoSetSize(Math.ceil(ww / 2), Math.ceil(hh / 2));
    this.gtao.output = GTAOPass.OUTPUT.Default;
    // Radius is WORLD units — the casino is tens of units across, so the example's
    // 0.5 was invisible here. Larger radius + a real denoise pass so the contact
    // shadows actually read. (Tunable; dial `scale` down if it gets muddy.)
    // 8 samples (was 16) at half res: ~4x cheaper AO for a barely-visible change.
    this.gtao.updateGtaoMaterial({ radius: 2.0, scale: 1.3, thickness: 1.5, distanceExponent: 1.0, samples: 8, screenSpaceRadius: false });
    this.gtao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 6, radiusExponent: 1, rings: 2, samples: 8 });
    this.gtao.enabled = this.quality.ao;
    // Feed GTAO the depth the BEAUTY pass already wrote instead of letting it
    // re-render the world for its own G-buffer.
    //
    // This was the single largest cost on High. GTAOPass renders the entire
    // scene a second time with a normal material; measured, High submitted 3307
    // draws against Low's 1103 — the same scene three times over (beauty, GTAO
    // G-buffer, shadow map) — and 18.4ms of the 21ms frame was draw submission.
    // The depth is identical to what we just rendered, so re-rendering to get it
    // is pure waste.
    //
    // Trade-off: with no normal texture supplied, GTAO reconstructs normals from
    // depth. Slightly softer on high-curvature surfaces than a real normal
    // buffer, which is a fair price for a third of the frame.
    this.sceneDepth = new THREE.DepthTexture(1, 1);
    this.sceneDepth.format = THREE.DepthStencilFormat;
    this.sceneDepth.type = THREE.UnsignedInt248Type;
    this.attachSceneDepth(w * this.renderScale, h * this.renderScale);
    this.gtao.setGBuffer(this.sceneDepth);
    this.composer.addPass(this.gtao);
    // Lower strength + higher threshold so only true neon blooms (not skin/lights
    // or bright reflective surfaces).
    //
    // Selective bloom has now been tried and reverted TWICE (8950125, e61fa26).
    // The second attempt was cheap enough — sharing the beauty depth removed the
    // prepass — but the look was wrong: emitters render full-res while the blur
    // steps at QUARTER-res texel spacing, so the effective radius is 4x what it
    // reads as, and distant neon smeared over everything around it. Landing it
    // needs a proper downsample chain (full -> half -> quarter) and someone
    // looking at the result. Not a config tweak.
    this.bloomPass = new UnrealBloomPass(new THREE.Vector2(w, h), 0.32, 0.5, 0.92);
    this.bloomPass.enabled = this.quality.bloom;
    this.composer.addPass(this.bloomPass);
    // Subtle cinematic grade: warm tint, gentle saturation, soft vignette — the
    // "shot in a casino at night" finish. Applied before the tone-map/sRGB output.
    this.composer.addPass(new ShaderPass({
      uniforms: {
        tDiffuse: { value: null },
        uTint: { value: new THREE.Color(1.03, 1.0, 0.95) },
        uSat: { value: 1.08 },
        uVig: { value: 0.55 },
      },
      vertexShader: "varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
      fragmentShader: `
        uniform sampler2D tDiffuse; uniform vec3 uTint; uniform float uSat; uniform float uVig; varying vec2 vUv;
        void main() {
          vec4 c = texture2D(tDiffuse, vUv);
          vec3 col = c.rgb * uTint;
          float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
          col = mix(vec3(l), col, uSat);
          vec2 d = vUv - 0.5;
          col *= clamp(1.0 - uVig * dot(d, d), 0.0, 1.0);
          gl_FragColor = vec4(col, c.a);
        }
      `,
    }));
    this.composer.addPass(new OutputPass());
    // Antialiasing, LAST — after OutputPass, deliberately. The renderer runs with
    // antialias:false (its MSAA backbuffer would only cover the final blit), so
    // without this pass every edge in the scene is raw-aliased. SMAA's edge
    // detection is luma-thresholded and tuned for TONE-MAPPED sRGB, so it has to
    // see OutputPass's result — run before it, on the linear HDR buffer where
    // neon sits well above 1.0, the thresholds are meaningless and it barely
    // catches an edge. EffectComposer picks the last ENABLED pass to draw to the
    // screen, so toggling this off cleanly hands that back to OutputPass.
    this.smaaPass = new SMAAPass(w * this.renderScale, h * this.renderScale);
    this.smaaPass.enabled = this.quality.smaa;
    this.composer.addPass(this.smaaPass);

    // Soften the global PBR reflections so glossy/flat surfaces read as a sheen,
    // not mirrors (the whole scene was reflecting the environment too hard).
    this.tameReflections();
    // Resolve indoor/outdoor before the first frame: the spawn point (0, -54) is
    // in the courtyard, so starting on the interior env would reflect warm
    // ceiling lamps out on the plaza until the first 3 Hz tick corrected it.
    this.updateEnvironment();
    this.applyReflections(this.quality.reflections);

    this.attachInput();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(container);
    camera.updateCamera(this, true);
    this.renderer.setAnimationLoop(() => this.frame());
    // Warm the upper floors' GPU shaders in the background once the start floor
    // has had a moment to render, so the first walk upstairs doesn't stall a
    // couple seconds compiling them. (See prewarmFloors.) Then RE-warm after the
    // streamed PBR maps settle — every landed map mints a new program key, so
    // the 900ms pass alone left stale programs behind and the stair-crossing
    // recompile freeze came back for anyone who climbed after the maps arrived.
    this.later(() => { void this.prewarmFloors(); }, 900);
    this.later(() => {
      // Hold the unsubscribe: the pending list is module-level and only drains
      // on LoadingManager.onLoad, so without this a closure over `this` keeps
      // the whole scene reachable after unmount — and if a map 404s or the
      // player leaves mid-stream it never drains, retaining one dead scene per
      // visit for the life of the page.
      this.pbrIdleOff = onPbrStreamIdle(() => { if (!this.disposed) void this.prewarmFloors(); });
    }, 1500);
  }

  /** window.setTimeout that is cancelled on dispose() and won't run after it.
   *  Bare setTimeouts here fire into a torn-down scene. */
  later(fn: () => void, ms: number): void {
    const id = window.setTimeout(() => {
      this.pendingTimers.delete(id);
      if (!this.disposed) fn();
    }, ms);
    this.pendingTimers.add(id);
  }

  /** Compile the shader programs for the floors the player hasn't visited yet,
   *  in the background, so changing floors is seamless instead of stalling for a
   *  couple seconds while their materials compile on first reveal.
   *
   *  cullFloorLights() swaps the active point-light set per floor, and three keys
   *  shader programs by the live light counts — so a floor's programs only exist
   *  after it has rendered under its own lighting once. We compile under each
   *  floor's light set here. compileAsync() links the programs in parallel
   *  (KHR_parallel_shader_compile) off the critical path; we set then restore the
   *  light visibility synchronously around the call (before the next frame draws)
   *  so no rendered frame ever flashes another floor's lights. */
  prewarming = false;
  async prewarmFloors() {
    if (this.prewarming) return; // one pass at a time (a re-run can queue behind)
    this.prewarming = true;
    this.opts.onBusy?.(true);
    // First, a one-time full-scene compile under the CURRENT floor's lighting.
    // compileAsync() walks the whole scene tree (visible AND hidden objects), so
    // this links the programs for things that start culled/off-screen on this floor
    // — NPCs out of view, the fireworks Points, effect overlays, etc. — before they
    // first appear. Without it each one stalls the frame it pops into view (the
    // "loads in as you walk" hitch). The CPU-side build is one-time; the GPU link is
    // parallel/off-thread. Already-compiled (visible) materials are cache hits.
    if (!this.disposed) {
      try { await this.renderer.compileAsync(this.scene, this.camera); } catch { /* context lost / disposed — ignore */ }
    }
    // Warm the floors the player is most likely to reach FIRST (nearest floor
    // wins the race to the staircase — the old front-to-back order could still
    // be compiling floor 3 when the player climbed to floor 1).
    const floors = [...new Set(this.floorLights.map((fl) => fl.f))]
      .sort((a, b) => Math.abs(a - this.currentFloor) - Math.abs(b - this.currentFloor));
    for (const f of floors) {
      if (this.disposed) { this.prewarming = false; return; }
      if (f === this.currentFloor) continue; // already warm — it's on screen
      // Activate this floor's lighting (same rule as cullFloorLights). The CPU-side
      // program build inside compileAsync runs synchronously on this line; the
      // returned promise resolves once the parallel GPU link finishes.
      for (const fl of this.floorLights) fl.l.visible = Math.abs(fl.f - f) <= 1;
      const done = this.renderer.compileAsync(this.scene, this.camera);
      // Restore the player's real lighting immediately — before any frame renders.
      this.litFloor = -99;
      this.cullFloorLights();
      try { await done; } catch { /* context lost / disposed mid-compile — ignore */ }
    }
    this.prewarming = false;
    this.opts.onBusy?.(false);
  }

  // PERF: colliders bucketed per floor — resolvePoint/wallBetween run for the
  // player + every NPC/roamer each frame, and scanning only the current floor's
  // ~quarter of the array beats filtering the whole world every call.
  collidersByFloor = new Map<number, AABB[]>();
  addBox(minX: number, maxX: number, minZ: number, maxZ: number, floor = 0, top = Infinity, bottom = -Infinity) {
    const box: AABB = { minX, maxX, minZ, maxZ, floor, top, bottom };
    this.boxColliders.push(box);
    const arr = this.collidersByFloor.get(floor);
    if (arr) arr.push(box); else this.collidersByFloor.set(floor, [box]);
  }
  platforms: Platform[] = [];
  addPlatform(minX: number, maxX: number, minZ: number, maxZ: number, yLo: number, yHi: number, axis: "x" | "z" | "flat") {
    this.platforms.push({ minX, maxX, minZ, maxZ, yLo, yHi, axis });
  }

  /** The PBR RoomEnvironment is applied to every MeshStandardMaterial at full
   *  strength, so glossy and even semi-matte surfaces mirror it hard — the floors
   *  and walls read as glary across the casino. Cap envMapIntensity scene-wide so
   *  reflections become a soft sheen instead of a mirror. Emissive (neon) output
   *  is unaffected. Run once after the world is built; each shared material is
   *  scaled only once. */
  tameReflections(cap = 0.32) {
    const seen = new Set<THREE.Material>();
    this.scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const m of mats) {
        if (!m || seen.has(m)) continue;
        seen.add(m);
        const sm = m as THREE.MeshStandardMaterial;
        if (sm.isMeshStandardMaterial && (sm.envMapIntensity ?? 1) > cap) {
          sm.envMapIntensity = cap;
        }
      }
    });
  }

  /** Apply the reflection level: toggle the env map + per-material envMapIntensity.
   *  "none" drops the env entirely; "some" keeps reflections only on glass/metal/mirror
   *  surfaces (matte stuff like flooring + alarm housings goes flat); "all" restores it. */
/** Under the open night sky? Drives which environment map reflects.
   *
   *  Three cases, and the third is why this isn't just a floor check:
   *    - inside a room, `outdoor` says so directly (courtyard, roof deck);
   *    - riding the lift is always indoors;
   *    - outside the ROOMS grid it's the street... UNLESS it's one of the
   *      windowless strip venues, which sit outside the grid entirely and would
   *      otherwise be lit as if they had no roof.
   *
   *  Floor number is deliberately not used: floor 0 spans both the gaming hall
   *  and the open plaza. */
  isOutdoors(): boolean {
    if (this.ridingElevator >= 0) return false;
    const room = roomAt(this.pos.x, this.pos.z, this.currentFloor);
    if (room) return room.outdoor === true;
    return !insideVenueInterior(this.pos.x, this.pos.z, this.feetY);
  }

  /** Swap the reflected environment when the player crosses inside/outside.
   *
   *  Cheap: both maps are PMREM'd up front and this only assigns when the state
   *  actually flips. Swapping scene.environment between two PMREM textures of
   *  the same type doesn't re-key shader programs, so there's no recompile. */
  updateEnvironment(): void {
    const out = this.isOutdoors();
    if (out === this.outdoors) return;
    this.outdoors = out;
    this.envTex = out ? this.envNight : this.envInterior;
    if (this.quality.reflections !== "none") this.scene.environment = this.envTex;
  }

  applyReflections(level: ReflectionLevel) {
    this.scene.environment = level === "none" ? null : this.envTex;
    const seen = new Set<THREE.Material>();
    this.scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const m of mats) {
        const sm = m as THREE.MeshStandardMaterial;
        if (!sm || !sm.isMeshStandardMaterial || seen.has(sm)) continue;
        seen.add(sm);
        if (sm.userData.baseEnvI === undefined) sm.userData.baseEnvI = sm.envMapIntensity ?? 1;
        const base = sm.userData.baseEnvI as number;
        // NONE zeroes every intensity too (belt + braces with the nulled scene
        // environment — also catches any material carrying its own envMap).
        // SOME keeps glass (transparent), metal (metalness) + mirror-smooth (low roughness);
        // everything matte (flooring, alarm housings, walls) goes flat.
        const keep = level === "all" || (level === "some" && (sm.transparent || (sm.metalness ?? 0) > 0.45 || (sm.roughness ?? 1) < 0.22));
        sm.envMapIntensity = keep ? base : 0;
        // NONE also dulls glossy opaques: with no environment, what's left on
        // them is the room-light pool's point-light speculars (invisible
        // fixtures at y≈5 → "phantom stage light" streaks on the marble) — to
        // the player "reflections: none" must read as "no shiny floors".
        // The scalar alone isn't enough: PBR floors stream a roughnessMap that
        // MULTIPLIES it (smooth map spots stay smooth), so the map comes off
        // too. userData.dullSpecular is honored by the async map loaders in
        // pbrTextures.ts (roughness.jpg can land after this runs). Bases are
        // stashed + restored when switching back to some/all.
        if (sm.userData.baseRough === undefined) sm.userData.baseRough = sm.roughness ?? 1;
        const baseRough = sm.userData.baseRough as number;
        const dull = level === "none" && !sm.transparent;
        sm.userData.dullSpecular = dull;
        if (sm.userData.baseRoughMap === undefined) sm.userData.baseRoughMap = sm.roughnessMap ?? null;
        sm.roughness = dull ? Math.max(baseRough, 0.85) : baseRough;
        const wantMap = dull ? null : (sm.userData.baseRoughMap as THREE.Texture | null);
        if (sm.roughnessMap !== wantMap) { sm.roughnessMap = wantMap; sm.needsUpdate = true; }
      }
    });
  }

  /** Reparent every static sprite (station name tags, neon signs, wayfinding)
   *  from the main scene into the overlay labelScene at its world position, so
   *  GTAO stops blackening their quads. Run once, after the static world is built
   *  but before any avatars exist. */
  hoistLabelSprites() {
    const sprites: THREE.Sprite[] = [];
    this.scene.traverse((o) => { if ((o as THREE.Sprite).isSprite) sprites.push(o as THREE.Sprite); });
    for (const sp of sprites) {
      sp.getWorldPosition(sp.position); // bake to world coords (labelScene is at origin)
      sp.removeFromParent();
      this.labelScene.add(sp);
      if (sp.userData.neon) this.neonSigns.push({ sp, phase: Math.random() * 6.28 });
    }
  }


  // ── World geometry (all procedural — no asset files) ────────────────────
  buildWorld() {
    // Even ambient + sky/ground fill carry all the (ceiling-enclosed) rooms now
    // that per-room point lights are gone — much cheaper, reads as soft interior.
    // Low global fill — rooms read genuinely dark and moody, lit mostly by their
    // own local light pools + emissive fixtures (real-casino contrast, not a flat
    // flood). Kept just high enough to stay readable.
    //
    // Anime mode lifts all three and re-tints them. Cel-painted backgrounds have
    // a much higher black point than a photoreal night render — the deep-contrast
    // "real casino at 2am" look is exactly what the style is NOT — so the fill
    // goes up, the sky half of the hemisphere turns rose, and the ground half
    // turns warm. This is the single biggest contributor to the mode reading as
    // "painted" rather than as "the same scene with pink trees in it".
    const anime = this.animeStyle;
    this.scene.add(new THREE.AmbientLight(anime ? 0x9a86a0 : 0x70695c, anime ? 0.62 : 0.42));
    this.scene.add(new THREE.HemisphereLight(
      anime ? 0xffd6e4 : 0xfde6c8,
      anime ? 0x4a3a48 : 0x2a2230,
      anime ? 0.58 : 0.38,
    ));
    const key = new THREE.DirectionalLight(anime ? 0xffe4d6 : 0xfff0d8, anime ? 0.6 : 0.48);
    key.castShadow = this.quality.shadows;
    this.keyLight = key;
    // The shadow frustum FOLLOWS the player instead of covering the whole map.
    //
    // It used to be a fixed box spanning x[-44,70] by z[-60,WORLD.maxZ] — ~114
    // world units of width squeezed onto a 1024 map, i.e. ~11 cm per shadow
    // texel, then PCFSoft on top. That is why shadows read as vague dirt under
    // the furniture rather than as contact: the map simply had no resolution
    // left, and most of it was spent on street the player wasn't standing in.
    //
    // A 48-unit box that tracks the player is ~4.7 cm per texel on the SAME 1024
    // map the fixed frustum used — still well over 2x sharper, at exactly the
    // old cost. (This briefly used a 2048 map for ~5x; that quadrupled the depth
    // pass, which re-renders at 30 Hz while walking, and showed up as periodic
    // frame spikes. The frustum is where the win is; the map size was greed.)
    key.shadow.mapSize.set(1024, 1024);
    const cam = key.shadow.camera;
    cam.left = -SHADOW_HALF; cam.right = SHADOW_HALF;
    cam.top = SHADOW_HALF; cam.bottom = -SHADOW_HALF;
    // Depth range along the light ray. Kept deliberately generous (well past the
    // box centre in both directions) so the set of geometry that casts is the
    // same as before — floor/ceiling slabs never castShadow (see addSlab), so
    // stacked floors don't occlude each other and this stays correct per-floor.
    cam.near = 0.5; cam.far = SHADOW_OFFSET.length() + 60;
    // Depth bias, re-tuned for the tighter frustum above. -0.0004 was chosen
    // against the old ~11 cm texels; at ~2.3 cm that much offset visibly detaches
    // contact shadows from their caster (peter-panning), which would throw away
    // most of the sharpness just won. normalBias does the heavy lifting instead:
    // it offsets along the surface normal in WORLD units, so unlike `bias` it
    // stays correct as texel size changes and handles curved/angled casters far
    // better. TUNING NOTE: if any acne shows up, raise normalBias before
    // reaching for bias.
    key.shadow.bias = -0.0001;
    key.shadow.normalBias = 0.02;
    // A DirectionalLight aims at light.target, which must be in the scene graph
    // for its world matrix to update.
    key.target = this.shadowTarget;
    this.scene.add(this.shadowTarget);
    this.scene.add(key);
    this.updateShadowFrustum();

    // Polished marble walkway ring through the center of the hall for shine —
    // or, in anime mode, a raked gravel ring around the medallion. Same radii,
    // same walkable ground: a karesansui bed is the one thing a Japanese hall
    // puts at the foot of its centrepiece, and it reads at a glance from the
    // mezzanine rails two floors up, which a dark polished ring never did.
    const walkway = new THREE.Mesh(
      new THREE.RingGeometry(6.5, 9, 64),
      this.animeStyle
        ? rakedGravelMaterial()
        : new THREE.MeshStandardMaterial({ color: 0x141822, roughness: 0.22, metalness: 0.5 }),
    );
    walkway.rotation.x = -Math.PI / 2;
    walkway.position.y = 0.012;
    this.scene.add(walkway);

    // Building shell: per-floor carpet/ceiling, all walls + doorways + EXIT
    // signs + their wall colliders (the doorway gaps stay walkable), plus the
    // stairs + elevator (whose moving platforms the scene animates).
    const built = buildBuilding(this.scene, (a, b, c, d, f, top) => this.addBox(a, b, c, d, f, top));
    this.elevators = built.elevators.map((b): ElevRT => {
      const floors: number[] = [];
      for (let f = 0; f <= Math.round(b.spec.yHigh / FLOOR_RISE); f++) floors.push(f);
      return {
        b, floors, cx: (b.spec.minX + b.spec.maxX) / 2, cz: (b.spec.minZ + b.spec.maxZ) / 2,
        y: b.spec.yLow, atFloor: 0, destFloor: 0, phase: "idle", door: 0, dwellUntil: 0,
      };
    });
    // Manual doors start propped open; auto (bathroom) doors start shut.
    this.doors = built.doors.map((h) => ({ h, target: h.auto ? h.closed : h.open }));
    this.discoTiles = built.discoTiles;
    this.spotlightCones = built.spotlightCones;
    fx.spawnDancers(this);
    fx.setupFireworks(this);

    // Mark the transform-animated building parts so the static merge pass skips
    // them (they'd otherwise freeze in place baked into a merged mesh). The cab's
    // static shaft/landing furniture is NOT tagged, so it still merges.
    for (let ei = 0; ei < this.elevators.length; ei++) {
      const el = this.elevators[ei];
      el.b.platform.userData.noMerge = true; // cab subtree (incl. car doors) rides via ancestor check
      for (const ln of el.b.landings) {
        ln.doorL.userData.noMerge = true; ln.doorR.userData.noMerge = true; // slide open
        ln.indicator.userData.noMerge = true;                               // emissive blinks
        // Teeny live position screen beside the indicator: shows which floor
        // the CAB is on right now (map swaps among 4 cached digit textures).
        const mat = new THREE.MeshBasicMaterial({ map: liftFloorTex(0) });
        const screen = new THREE.Mesh(new THREE.PlaneGeometry(0.42, 0.3), mat);
        screen.position.set(el.cx - 1.0, floorBaseY(ln.floor) + 3.1, el.b.spec.minZ - 0.14);
        screen.rotation.y = Math.PI; // face the landing (doors open toward −z)
        screen.userData.noMerge = true;
        this.scene.add(screen);
        this.liftScreens.push({ el: ei, mat });
      }
      this.liftLive.push(-1);
      this.liftPrevPhase.push("idle");
    }
    for (const d of this.doors) d.h.pivot.userData.noMerge = true; // swings open (leaf is a child)

    for (const s of STATIONS) this.buildStation(s);

    // All the immersive props (bar, diner, restrooms, VIP pit, banks, plants,
    // safety gear, staff) + their colliders + warm accent lights.
    const { alarm, bathrooms, stripDoors } = buildDecor(
      this.scene,
      (a, b, c, d, f, t, bo) => this.addBox(a, b, c, d, f, t, bo),
      (a, b, c, d, lo, hi, ax) => this.addPlatform(a, b, c, d, lo, hi, ax),
    );
    this.alarmPulls = alarm.pulls;
    // Collect every strobe lens in the WHOLE scene — buildSafety's building strobes
    // plus any added by later decor (e.g. the strip-building restroom strobes, built
    // after buildSafety ran) — and tag each with its building's alarm zone (by world
    // position) so the alarm flashes per-building. getWorldPosition updates ancestors,
    // so it's correct even pre-render.
    this.alarmLenses = [];
    { const lp = new THREE.Vector3(); this.scene.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh && m.userData.alarmLens) {
          this.alarmLenses.push(m);
          m.getWorldPosition(lp); m.userData.alarmZone = this.alarmZoneAt(lp.x, lp.z);
        }
      }); }
    this.bathrooms = bathrooms;
    this.stripDoors = stripDoors;
    // Stall doors swing and faucet streams toggle at runtime → keep them out of
    // the static merge/freeze pass (same reason as the elevator/door leaves).
    for (const st of bathrooms.stalls) st.pivot.userData.noMerge = true;
    for (const sk of bathrooms.sinks) sk.stream.userData.noMerge = true;

    this.buildLeaderboardScreen();

    // Index every point light by the floor it sits on so we can switch off the
    // ones the player can't see (big forward-rendering win — see cullFloorLights).
    const wp = new THREE.Vector3();
    this.scene.traverse((o) => {
      const pl = o as THREE.PointLight;
      if (pl.isPointLight) {
        pl.getWorldPosition(wp);
        const f = Math.max(0, Math.floor(wp.y / FLOOR_RISE));
        // Room ceiling lights (lots of them) feed the fixed pool and are hidden
        // outright; accent/decor point lights keep the ±1 floor window as before.
        if (pl.userData.roomLight) {
          pl.visible = false;
          this.roomLights.push({ l: pl, f, wx: wp.x, wy: wp.y, wz: wp.z, d2: 0 });
        } else {
          this.floorLights.push({ l: pl, f });
        }
      }
      const fire = o.userData.fire as { flames: THREE.Object3D[]; light: THREE.PointLight; baseI: number; phase: number } | undefined;
      if (fire) this.fires.push(fire);
      const fnt = o.userData.fountain as typeof this.fountains[number] | undefined;
      if (fnt) this.fountains.push(fnt);
      const sig = o.userData.trafficSignal as { heads: { group: string; lamps: Record<string, THREE.Mesh> }[] } | undefined;
      if (sig) this.signalHeads.push(...sig.heads);
      const ped = o.userData.pedSignal as typeof this.pedSignals[number] | undefined;
      if (ped) this.pedSignals.push(ped);
      if (o.userData.parts && o !== this.avatar) { o.getWorldPosition(wp); this.cullDetail.push({ o, wx: wp.x, wz: wp.z }); } // static decor avatar
    });
    // Build the fixed room-light pool (always-visible, so the point-light count is
    // constant → no per-walk shader recompiles). cullRoomLights() drives their
    // position/colour/intensity from the nearest real ceiling pools.
    for (let i = 0; i < this.ROOM_POOL_SIZE; i++) {
      const p = new THREE.PointLight(0xffffff, 0, 20, 2);
      p.castShadow = false;
      this.roomLightPool.push(p);
      this.scene.add(p);
    }
    this.cullFloorLights();
    traffic.setupCars(this);
    // Lift the label/sign sprites into the overlay scene FIRST, while the station
    // hierarchy is still intact (so their baked world positions are correct) and
    // before the merge/freeze flattens everything.
    this.hoistLabelSprites();
    // Anime mode's catch-all colour grade. Runs AFTER every builder has finished
    // (so it sees the venue-local materials declared inside them) and BEFORE the
    // merge (which dedups by material appearance — grading afterwards would leave
    // materials that are now identical sitting in separate draw calls).
    if (this.animeStyle) applyAnimeGrade(this.scene);
    // Collapse the repeated static decor/structure into a few merged draws, then
    // freeze the now-static world's matrices (order matters: merge removes meshes,
    // freeze bakes what remains). Both run before any avatar is added.
    // Bake static decor avatars down before the world merge + freeze.
    this.mergeStaticAvatars();
    mergeSceneStatics(this.scene);
    this.freezeStaticMatrices();
    // Collect the merged venue-interior meshes (tagged by mergeSceneStatics)
    // for the 3 Hz distance cull — whole windowless interiors stop drawing
    // when the player is far away (the "static LOD" fill-rate lever).
    this.interiorStatics = [];
    this.scene.traverse((o) => { if (o.userData.cullRect) this.interiorStatics.push(o); });
    this.cullInteriorStatics();
    // DEV: name whatever three is warning about. The warning fires in the FIRST
    // few frames and then stops, so arm the probe here — buildWorld finishes
    // before anything renders. A hand-run window.__ceTraceTextureWarn() from the
    // console is always minutes too late, which is why three console sessions
    // came back clean while the log plainly showed the warning.
    if (import.meta.env.DEV) this.traceTextureWarning();
    // Later-loading assets (the stripper GLBs stream in well after this) can
    // introduce their own, so still sweep once the scene has settled.
    this.later(() => { this.auditTextures(); }, 4000);
  }

/** DEV: catch the "no image data found" warning IN THE ACT and name the object
   *  and material that triggered it.
   *
   *  Two static audits of the scene graph found nothing while three warned nine
   *  times a frame, which means the texture isn't reachable by walking materials
   *  from the scene root — so stop walking and observe instead. three calls
   *  object.onBeforeRender immediately before setProgram uploads that object's
   *  uniforms, which is where the warning comes from; chaining onto it records
   *  exactly what was about to be drawn.
   *
   *  Self-uninstalls after the first hit. window.__ceTraceTextureWarn(). */
  traceTextureWarning(): void {
    const originalWarn = console.warn;
    let current: { obj: string; mat: string; matObj: THREE.Material | null } = { obj: "?", mat: "?", matObj: null };
    const restores: (() => void)[] = [];

    for (const root of [this.scene, this.labelScene]) {
      root.traverse((o) => {
        const prev = o.onBeforeRender;
        o.onBeforeRender = function (renderer, scene, camera, geometry, material, group) {
          current = {
            obj: o.name || o.type,
            mat: (material as THREE.Material)?.type ?? "?",
            matObj: (material as THREE.Material) ?? null,
          };
          prev.call(this, renderer, scene, camera, geometry, material, group);
        };
        restores.push(() => { o.onBeforeRender = prev; });
      });
    }

    let finished = false;
    const done = () => {
      finished = true;
      console.warn = originalWarn;
      for (const r of restores) r();
    };
    // The onBeforeRender chain costs a closure call per object per frame, so it
    // must not outlive the diagnostic. If the warning never comes, drop it.
    this.later(() => {
      if (finished) return;
      done();
      originalWarn("[ce] texture-warning probe expired without firing — uninstalled.");
    }, 15000);

    console.warn = (...args: unknown[]) => {
      if (typeof args[0] === "string" && args[0].includes("no image data found")) {
        done();
        // Name the exact slot, not just the material — "which map is empty" is
        // the part that says what to fix.
        let slot = "(not found on this material)";
        const m = current.matObj as unknown as Record<string, unknown> | null;
        if (m) {
          for (const k of Object.keys(m)) {
            const t = m[k] as THREE.Texture | undefined;
            if (t?.isTexture && t.image === null && !(t as { isRenderTargetTexture?: boolean }).isRenderTargetTexture) {
              slot = k;
              break;
            }
          }
          const uni = (m as { uniforms?: Record<string, { value?: unknown }> }).uniforms;
          if (uni && slot.startsWith("(")) {
            for (const k of Object.keys(uni)) {
              const t = uni[k]?.value as THREE.Texture | undefined;
              if (t?.isTexture && t.image === null) { slot = `uniforms.${k}`; break; }
            }
          }
        }
        originalWarn("[ce] TRACED — imageless texture on object:", current.obj,
          "| material:", current.mat, "| slot:", slot, current.matObj);
        return;
      }
      originalWarn(...(args as []));
    };
    originalWarn("[ce] texture-warning probe armed — it will report on the next warning.");
  }

  /** Find textures three will warn about: "Texture marked for update but no
   *  image data found".
   *
   *  three's exact test is `isRenderTargetTexture === false && version > 0 &&
   *  image === null`, and it re-warns EVERY frame the texture is bound because
   *  the upload never happens to clear it.
   *
   *  The original version of this could not fire at all: it read
   *  `texture.needsUpdate`, which on THREE.Texture is a SETTER WITH NO GETTER,
   *  so the check was always undefined. It also only walked `scene` and only
   *  five named slots. It now walks both scenes, every named map slot, AND
   *  ShaderMaterial uniforms — the warning arrives via the generic uniform
   *  upload path, so a custom shader's sampler is just as likely a source as a
   *  standard material's map. */
  auditTextures(): number {
    const seen = new Set<THREE.Texture>();
    const SLOTS = ["map", "emissiveMap", "normalMap", "roughnessMap", "metalnessMap",
      "alphaMap", "aoMap", "bumpMap", "displacementMap", "lightMap", "specularMap",
      "envMap", "matcap", "gradientMap", "clearcoatMap", "sheenColorMap",
      "transmissionMap", "iridescenceMap"] as const;
    let found = 0;
    const check = (t: unknown, where: string) => {
      const tex = t as THREE.Texture | null | undefined;
      if (!tex || !tex.isTexture || seen.has(tex)) return;
      seen.add(tex);
      if ((tex as { isRenderTargetTexture?: boolean }).isRenderTargetTexture) return;
      if (tex.version > 0 && tex.image === null) {
        found++;
        console.warn("[ce] imageless texture flagged for upload:", where, tex.name || "(unnamed)", tex);
      }
    };
    // Scene-level environment/background are uniforms too, and belong to no material.
    check(this.scene.environment, "scene.environment");
    check(this.scene.background, "scene.background");
    for (const root of [this.scene, this.labelScene]) {
      root.traverse((o) => {
        const raw = (o as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
        if (!raw) return;
        for (const mm of Array.isArray(raw) ? raw : [raw]) {
          const where = `${mm.type} on ${o.name || o.type}`;
          for (const slot of SLOTS) check((mm as unknown as Record<string, unknown>)[slot], `${where}.${slot}`);
          const uni = (mm as unknown as { uniforms?: Record<string, { value?: unknown }> }).uniforms;
          if (uni) for (const k of Object.keys(uni)) check(uni[k]?.value, `${where}.uniforms.${k}`);
        }
      });
    }
    console.warn(found
      ? `[ce] ${found} imageless texture(s) — each re-warns every frame it is bound.`
      : "[ce] no imageless textures found (checked scene + labels, map slots + shader uniforms).");
    return found;
  }

  interiorStatics: THREE.Object3D[] = [];
  /** Hide merged venue-interior geometry beyond ~45u of its venue rect. The
   *  venues are windowless, so their interiors can't be seen from that far;
   *  well inside the radius before any doorway, so nothing visibly pops. */
  cullInteriorStatics() {
    for (const m of this.interiorStatics) {
      const r = m.userData.cullRect as { minX: number; maxX: number; minZ: number; maxZ: number };
      m.visible = distToBox(this.pos.x, this.pos.z, r.minX, r.minZ, r.maxX, r.maxZ) < 45;
    }
  }

  /** The whole world built so far is static — only the elevators, doors, and fire
   *  flames move by transform from here on (avatars/cards/puffs are added AFTER
   *  this and keep auto-update). Bake every current matrix once, then stop the
   *  per-frame matrix recompute for the ~2k static meshes (a real main-thread win
   *  in updateMatrixWorld) and re-enable only the handful the scene animates. */
/** Collapse each STATIC decor avatar from ~9 draws to one per material.
   *
   *  Measured on floor 1: 191 of the frame's draws were avatar parts, and 158 of
   *  those shared a single material (AVATAR_BODY_MAT, vertex-coloured). They cost
   *  a draw each purely because a built avatar is a Group of separate limb meshes
   *  — a shape that only earns its keep if something animates the limbs.
   *
   *  The decor avatars (bank teller, diner cook, DJ, arms-up club dancers…) never
   *  animate, so their limbs can be baked into one mesh. Merged per avatar rather
   *  than globally so cullDetailObjects can still hide them individually at
   *  distance, which is worth more than the extra handful of draws.
   *
   *  Skips anything tagged userData.animatedAvatar — spawnDancers runs before the
   *  cullDetail sweep, so its five animated dancers are in this list too. */
  mergeStaticAvatars(): void {
    let before = 0, after = 0;
    for (const d of this.cullDetail) {
      const root = d.o;
      if (root.userData.animatedAvatar) continue;
      const byMat = new Map<THREE.Material, THREE.BufferGeometry[]>();
      const owners: THREE.Mesh[] = [];
      root.updateMatrixWorld(true);
      const inv = new THREE.Matrix4().copy(root.matrixWorld).invert();
      root.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh || Array.isArray(m.material) || !m.geometry) return;
        // Bake into the ROOT's local space so the group transform still applies.
        const g = m.geometry.clone().applyMatrix4(new THREE.Matrix4().multiplyMatrices(inv, m.matrixWorld));
        const arr = byMat.get(m.material as THREE.Material);
        if (arr) arr.push(g); else byMat.set(m.material as THREE.Material, [g]);
        owners.push(m);
      });
      if (owners.length < 2) continue;
      before += owners.length;
      const merged: THREE.Mesh[] = [];
      let ok = true;
      for (const [mat, geos] of byMat) {
        let g: THREE.BufferGeometry | null = null;
        try { g = geos.length > 1 ? mergeGeometries(geos, false) : geos[0].clone(); } catch { g = null; }
        if (!g) { ok = false; break; }
        g.computeBoundingSphere();
        merged.push(new THREE.Mesh(g, mat));
      }
      for (const g of byMat.values()) for (const x of g) x.dispose();
      if (!ok) { for (const m of merged) m.geometry.dispose(); before -= owners.length; continue; }
      for (const m of owners) { m.parent?.remove(m); if (!m.geometry.userData?.shared) m.geometry.dispose(); }
      for (const m of merged) root.add(m);
      after += merged.length;
    }
    if (before) console.debug(`[casino] static avatars: ${before} part draws -> ${after}`);
  }

  freezeStaticMatrices() {
    this.scene.updateMatrixWorld(true);
    this.scene.traverse((o) => { o.matrixAutoUpdate = false; });
    const wake = (o?: THREE.Object3D | null) => { if (o) o.matrixAutoUpdate = true; };
    for (const e of this.elevators) {
      wake(e.b.platform); wake(e.b.carDoorL); wake(e.b.carDoorR);
      for (const ln of e.b.landings) { wake(ln.doorL); wake(ln.doorR); }
    }
    // The key light and its aim point are repositioned every shadow update
    // (updateShadowFrustum). Frozen, position changes never reach their matrix,
    // so the "following" frustum silently stayed wherever it was built.
    wake(this.keyLight); wake(this.shadowTarget);
    for (const d of this.doors) wake(d.h.pivot);
    for (const d of this.stripDoors) { wake(d.left); wake(d.right); } // sliding glass storefront doors
    for (const f of this.fires) for (const fl of f.flames) wake(fl);
    for (const fn of this.fountains) for (const j of fn.jets) wake(j); // fountain jets pulse every frame
    for (const c of this.cars) wake(c.mesh); // NPC cars drive every frame — keep their matrices live
    for (const st of this.bathrooms.stalls) wake(st.pivot); // stall doors swing (stepBathrooms)
    for (const c of this.spotlightCones) wake(c); // club cones spin (stepNightclub) — frozen matrices froze the spin
    if (kartWorld) for (const k of kartWorld.pitKarts) wake(k); // drivable karts move when ridden
  }



  // Signal phase machine for the T-intersection. Each phase gives the lit lamp STATE
  // per group (matches the lamp keys built in decor) + which ped crossing may WALK.
  // The cross-street ("parallel") crosswalk only walks in the through phase — AFTER
  // the leading protected left clears. wbLeft: greenArrow = protected, green = permissive
  // (turn yielding to oncoming eastbound). ssRight gets a green overlap during the lead.
  // Protected/permissive lead-left runs on the EASTBOUND approach (its left heads
  // SOUTH onto the side street). During the protected phase the opposing WESTBOUND
  // through is held; the side-street RIGHT turn (→ westbound, which is clear) gets a
  // green overlap. ebL "greenArrow" = protected (green ball lights too), "green" =
  // permissive (yield to oncoming westbound).
  // NOTE: the (t, ped) timing here is mirrored server-side as `_SIGNAL_PHASES` in
  // cogs/activity_api.py — the server owns the cycle clock (broadcast as snapshot
  // `traffic_t`) so the roaming strippers cross when the WALK man is lit on every
  // screen. If you edit the phase durations or ped assignments, update BOTH.
  static readonly PHASES: {
    t: number; eb: string; ebL: string; wb: string; ssL: string; ssR: string; ped: "blvd" | "cross" | null;
  }[] = [
    { t: 6,   eb: "green",  ebL: "greenArrow", wb: "red",    ssL: "red",    ssR: "green",  ped: null },    // lead protected EB-left + ssR overlap
    { t: 3,   eb: "green",  ebL: "yellowArrow", wb: "red",   ssL: "red",    ssR: "yellow", ped: null },    // protected clearing (arrow → yellow)
    { t: 14,  eb: "green",  ebL: "green",      wb: "green",  ssL: "red",    ssR: "red",    ped: "cross" }, // thru both ways + permissive left; parallel crosswalk walks
    { t: 3,   eb: "yellow", ebL: "yellow",     wb: "yellow", ssL: "red",    ssR: "red",    ped: null },    // boulevard clearance
    { t: 1.5, eb: "red",    ebL: "red",        wb: "red",    ssL: "red",    ssR: "red",    ped: null },    // all-red
    { t: 12,  eb: "red",    ebL: "red",        wb: "red",    ssL: "green",  ssR: "green",  ped: "blvd" },  // side-street turns
    { t: 3,   eb: "red",    ebL: "red",        wb: "red",    ssL: "yellow", ssR: "yellow", ped: null },    // side-street clearance
    { t: 1.5, eb: "red",    ebL: "red",        wb: "red",    ssL: "red",    ssR: "red",    ped: null },    // all-red
  ];





  /** Run over the local player if they're standing in a MOVING car's footprint:
   *  charge a mandatory fine (React) + respawn in the courtyard. */
  carHitCooldown = 0;

  /** Reset the local player to the courtyard spawn (after getting run over). */
  respawn() {
    this.pos.set(0, 0, -54);
    this.feetY = 0; this.posY = 0; this.currentFloor = 0;
    this.vel.x = 0; this.vel.z = 0; this.vy = 0; this.grounded = true;
    this.bodyYaw = 0; this.yaw = 0; this.playingStation = null;
  }






  /** Light only the player's floor (± 1 for atrium/void bleed); the rest are
   *  off-screen, so switching them off cuts per-fragment lighting cost sharply.
   *  Cheap to call every frame — it no-ops unless the floor actually changed. */
  cullFloorLights() {
    if (this.currentFloor === this.litFloor) return;
    this.litFloor = this.currentFloor;
    for (const fl of this.floorLights) fl.l.visible = Math.abs(fl.f - this.currentFloor) <= 1;
    this.cullRoomLights();
  }

  /** Drive the fixed room-light pool from the nearest real ceiling pools on the
   *  current floor (within ~50u). Only the K nearest light up; far clusters (e.g.
   *  the whole casino's lights while you're out on the strip) contribute nothing —
   *  they only lit interior geometry hidden behind walls anyway.
   *
   *  Crucially the pool lights stay VISIBLE the whole time (we zero unused slots'
   *  intensity rather than hiding them), so the scene's point-light count is
   *  constant. That's what removes the per-walk shader recompile (the "things load
   *  in as you move, then it stutters" hitch): repositioning/recolouring a light is
   *  a cheap uniform update; changing how many lights exist is a program rebuild. */
  cullRoomLights() {
    const CULL2 = 50 * 50;
    const px = this.pos.x, pz = this.pos.z;
    // Collect in-range current-floor pools, then keep the K nearest.
    const near = this.roomNearScratch; near.length = 0;
    for (const fl of this.roomLights) {
      if (fl.f !== this.currentFloor) continue;
      const dx = fl.wx - px, dz = fl.wz - pz;
      const d2 = dx * dx + dz * dz;
      // GC: d2 rides the record itself — no per-call object literals (this ran
      // at 3Hz over every pool and was one of the periodic GC-blip sources).
      if (d2 < CULL2) { fl.d2 = d2; near.push(fl); }
    }
    near.sort((a, b) => a.d2 - b.d2);
    for (let i = 0; i < this.roomLightPool.length; i++) {
      const p = this.roomLightPool[i];
      const n = near[i];
      if (n) {
        const src = n.l;
        p.position.set(n.wx, n.wy, n.wz);
        p.color.copy(src.color);
        p.intensity = src.intensity;
        p.distance = src.distance;
        p.decay = src.decay;
      } else {
        p.intensity = 0; // unused slot — dark but still counted (constant light count)
      }
    }
  }
  roomNearScratch: { l: THREE.PointLight; f: number; wx: number; wy: number; wz: number; d2: number }[] = [];

  /** Distance-cull static decor avatars (each is many un-merged draws). */
  cullDetailObjects() {
    const CULL2 = this.decorCull * this.decorCull;
    const px = this.pos.x, pz = this.pos.z;
    for (const d of this.cullDetail) { const dx = d.wx - px, dz = d.wz - pz; d.o.visible = dx * dx + dz * dz < CULL2; }
    // Dense strip-bank name labels: cull only the far-back + the other level (so they
    // read from the entrance across the whole hall, but ~110 don't all draw at once).
    // The per-level gate already halves them; frustum culling trims the rest.
    const LBL2 = 60 * 60;
    for (const l of this.detailLabels) {
      const dx = l.x - px, dz = l.z - pz;
      l.sp.visible = dx * dx + dz * dz < LBL2 && Math.abs(this.feetY - l.y) < 3;
    }
  }

  /** Re-centre the shadow box on the player, snapped to the shadow map's texel
   *  grid.
   *
   *  The snap is what makes a moving shadow frustum usable. Without it the
   *  projection lands on slightly different texels every frame and every shadow
   *  edge in the scene boils/crawls as you walk — far more distracting than the
   *  soft shadows this replaced. Snapping in LIGHT space (not world) keeps the
   *  centre on a whole number of texels, so the sampled pattern is stable and
   *  the shadows simply translate with you.
   *
   *  Only called on the frames the depth map actually re-renders (see frame()),
   *  so this costs nothing while standing still. */
  updateShadowFrustum() {
    if (!this.keyLight.castShadow) return;
    const texel = (SHADOW_HALF * 2) / this.keyLight.shadow.mapSize.x;
    const c = this.shadowCentre.set(this.pos.x, this.feetY, this.pos.z);
    c.applyQuaternion(SHADOW_ROT_INV);
    c.x = Math.round(c.x / texel) * texel;
    c.y = Math.round(c.y / texel) * texel;
    c.applyQuaternion(SHADOW_ROT);
    this.shadowTarget.position.copy(c);
    this.shadowTarget.updateMatrixWorld();
    this.keyLight.position.copy(c).add(SHADOW_OFFSET);
    this.keyLight.updateMatrixWorld();
  }

  /** Change the internal render scale. This reallocates EVERY render target in the
   *  post stack (the composer's two buffers + GTAO's ~6 + bloom's mip chain), so it
   *  is a real GPU stall — only call it deliberately, never every frame. */
/** Point both composer buffers at our shared depth texture and size it.
   *
   *  EffectComposer ping-pongs between two targets, and which one the beauty
   *  pass writes to depends on how many passes have swapped before it — so the
   *  depth attachment goes on both rather than on a guess. Only the beauty pass
   *  writes depth (every later pass is a fullscreen quad with depthTest off), so
   *  sharing one texture between them is safe. */
  attachSceneDepth(w: number, h: number): void {
    const width = Math.max(1, Math.round(w)), height = Math.max(1, Math.round(h));
    // Size only — no needsUpdate. A DepthTexture is a render-target ATTACHMENT
    // that the GPU fills; flagging it dirty makes three try to upload pixel data
    // it doesn't have, which is the "Texture marked for update but no image data
    // found" warning. The attachment is (re)allocated by the render target.
    this.sceneDepth.image = { width, height };
    for (const rt of [this.composer.renderTarget1, this.composer.renderTarget2]) {
      rt.depthBuffer = true;
      rt.depthTexture = this.sceneDepth;
    }
    // The bloom pass shares the same attachment. Re-bound here because three
    // DISPOSES a target's depthTexture when that target is resized, so a
    // dynamic-resolution change tears it down for every other consumer.
    this.gtao?.setGBuffer(this.sceneDepth);
  }

  setRenderScale(s: number) {
    if (Math.abs(s - this.renderScale) < 0.001) return;
    this.renderScale = s;
    this.renderer.setPixelRatio(s);
    this.composer.setPixelRatio(s);
    this.attachSceneDepth(this.container.clientWidth * s, this.container.clientHeight * s);
  }

  /** Dynamic resolution: when frames run long (e.g. the whole casino fills the view
   *  from the strip — fill-rate bound), render the internal buffers at a lower pixel
   *  ratio and upscale; restore toward native when there's headroom.
   *
   *  Tuned to NOT thrash: each scale change reallocates every post-stack render
   *  target (a GPU stall), so we use a wide dead-band (~40–58 fps), re-evaluate at
   *  most once a second, and hold a settle window after each change. Without that,
   *  the reallocation spike itself feeds back and the resolution flips every frame —
   *  exactly the "walk around → freezes, FPS all over the place" symptom. */
  stepDynRes(dt: number) {
    if (!this.quality.dynamicRes) return;
    // Kart driving sweeps the view fast enough to oscillate the fps around the
    // threshold — each resulting scale change reallocates the whole post stack,
    // which reads as rhythmic stutter mid-lap. Hold the scale while riding.
    if (this.kartSim) return;
    // The frame right after a scale change is long (target reallocation) — don't let
    // that spike pollute the smoother or trigger another change.
    if (this.dynResCooldown > 0) { this.dynResCooldown -= dt; return; }
    this.dtEMA = this.dtEMA * 0.9 + dt * 0.1;
    this.dynResT += dt;
    if (this.dynResT < 1.0) return;
    this.dynResT = 0;
    const cap = Math.min(window.devicePixelRatio || 1, this.quality.pixelRatioCap);
    const floor = 0.66;
    let s = this.renderScale;
    if (this.dtEMA > 0.025 && s > floor) s = Math.max(floor, s - 0.15);     // sustained < ~40fps → downscale
    else if (this.dtEMA < 0.0172 && s < cap) s = Math.min(cap, s + 0.15);   // sustained > ~58fps → restore
    if (Math.abs(s - this.renderScale) > 0.001) {
      this.setRenderScale(s);
      this.dynResCooldown = 1.5;  // ignore the realloc spike + hold steady for 1.5s
      this.dtEMA = 1 / 60;        // judge the new resolution fresh
    }
  }

  /** Live graphics-quality switch (from the in-experience settings panel). Toggles
   *  the expensive post passes / shadow map / decor cull and re-clamps the render
   *  scale, all without rebuilding the scene. */
  exposureFor(pct: number | undefined, curve: ToneMapCurve = this.quality.toneMap): number {
    const v = typeof pct === "number" && pct === pct ? pct : 0;
    const clamped = Math.max(BRIGHTNESS_PCT_RANGE.min, Math.min(BRIGHTNESS_PCT_RANGE.max, v));
    const comp = curve === "agx" ? AGX_EXPOSURE_COMP : 1;
    return BRIGHT_EXPOSURE * comp * (1 + (clamped / 100) * BRIGHTNESS_SPAN);
  }

  applyQuality(q: QualitySettings) {
    const curveChanged = this.quality.toneMap !== q.toneMap;
    this.quality = q;
    this.renderer.toneMappingExposure = this.exposureFor(q.brightnessPct, q.toneMap);
    if (curveChanged) {
      // Tone mapping is compiled INTO every material's fragment shader, so
      // swapping the curve needs the same full recompile the shadow toggle does
      // — without it the scene keeps rendering through the old curve.
      this.renderer.toneMapping = toneMappingFor(q.toneMap);
      this.scene.traverse((o) => {
        const m = (o as THREE.Mesh).material;
        if (m) for (const mm of Array.isArray(m) ? m : [m]) mm.needsUpdate = true;
      });
    }
    this.gtao.enabled = q.ao;
    this.bloomPass.enabled = q.bloom;
    this.smaaPass.enabled = q.smaa;
    this.motes.setEnabled(q.motes);
    // Shadows: toggling the map needs a one-time material recompile so shadows
    // actually appear/disappear (a brief hitch, acceptable for a settings action).
    if (this.renderer.shadowMap.enabled !== q.shadows) {
      this.renderer.shadowMap.enabled = q.shadows;
      this.keyLight.castShadow = q.shadows;
      // The follow box is only maintained while shadows are on, so it's stale
      // (or never initialised) when they're switched back on — re-centre before
      // the first depth pass, or the first frame renders shadows from wherever
      // the player last had them enabled.
      this.updateShadowFrustum();
      this.renderer.shadowMap.needsUpdate = true;
      this.scene.traverse((o) => {
        const m = (o as THREE.Mesh).material;
        if (m) for (const mm of Array.isArray(m) ? m : [m]) mm.needsUpdate = true;
      });
    }
    this.applyReflections(q.reflections);
    this.decorCull = q.decorCull;
    this.cullDetailObjects();
    // Re-clamp the render scale to the new cap: snap to it when dynamic res is off,
    // else just keep under it (it can climb back up on its own when there's headroom).
    const cap = Math.min(window.devicePixelRatio || 1, q.pixelRatioCap);
    this.setRenderScale(q.dynamicRes ? Math.min(this.renderScale, cap) : cap);
    this.dynResCooldown = 1.5;
  }

  getQuality(): QualitySettings { return this.quality; }

  // ── Big wall-mounted live leaderboard screen (hall south wall) ────────────
  lbCanvas?: HTMLCanvasElement;
  lbTexture?: THREE.CanvasTexture;

  buildLeaderboardScreen() {
    const c = document.createElement("canvas");
    c.width = 1024; c.height = 560;
    this.lbCanvas = c;
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    this.lbTexture = tex;
    this.drawLeaderboard(null);

    // Mounted flush on the west hall wall (x = -28), facing east into the hall.
    const frame = new THREE.Mesh(
      new THREE.BoxGeometry(0.22, 5.2, 9.4),
      new THREE.MeshStandardMaterial({ color: 0x0a0c12, roughness: 0.5, metalness: 0.6 }),
    );
    frame.position.set(-27.84, 6.0, -8);
    const screen = new THREE.Mesh(
      new THREE.PlaneGeometry(9.0, 4.8),
      new THREE.MeshBasicMaterial({ map: tex }),
    );
    screen.rotation.y = Math.PI / 2; // face +X (into the hall)
    screen.position.set(-27.7, 6.0, -8);
    screen.userData.noMerge = true; // live CanvasTexture — keep its own draw call
    this.scene.add(frame, screen);
  }

  /** Refresh the leaderboard board with the latest standings (called by React). */
  setLeaderboard(rows: { name: string; currency: number }[]) {
    this.drawLeaderboard(rows);
  }

  drawLeaderboard(rows: { name: string; currency: number }[] | null) {
    const c = this.lbCanvas; if (!c) return;
    const g = c.getContext("2d")!;
    g.fillStyle = "#0a0c16"; g.fillRect(0, 0, c.width, c.height);
    // Header bar.
    g.fillStyle = "#1a1030"; g.fillRect(0, 0, c.width, 92);
    g.fillStyle = "#ffd24a"; g.font = "700 56px system-ui, sans-serif";
    g.textBaseline = "middle";
    g.fillText("🏆 TOP HIGH ROLLERS", 36, 48);
    if (!rows) {
      g.fillStyle = "#9aa3b6"; g.font = "500 34px system-ui, sans-serif";
      g.fillText("Loading standings…", 36, 160);
    } else {
      const top = rows.slice(0, 8);
      top.forEach((r, i) => {
        const y = 140 + i * 52;
        g.fillStyle = i === 0 ? "#ffd24a" : i === 1 ? "#cdd3e0" : i === 2 ? "#e0904a" : "#aeb6c8";
        g.font = "700 34px system-ui, sans-serif";
        g.fillText(`${i + 1}.`, 36, y);
        g.fillText(r.name.slice(0, 20), 110, y);
        g.textAlign = "right";
        g.fillStyle = "#57f287";
        g.fillText(`$${Math.round(r.currency).toLocaleString()}`, c.width - 36, y);
        g.textAlign = "left";
      });
    }
    if (this.lbTexture) this.lbTexture.needsUpdate = true;
  }

  buildStation(s: Station) {
    const group = new THREE.Group();
    group.position.set(s.x, s.y ?? floorBaseY(s.floor ?? 0), s.z);
    if (s.ry != null) group.rotation.y = s.ry;
    if (s.noProp) {
      // Decor already drew the cabinet/table; add only a smaller floating name label
      // (the strip banks are packed tighter than the main casino, so labels shrink).
      const sign = makeNameSprite(`${s.emoji} ${s.label}`);
      sign.position.y = s.kind === "slot" ? 2.6 : 2.4;
      sign.scale.multiplyScalar(0.62);
      group.add(sign);
      this.scene.add(group);
      this.detailLabels.push({ sp: sign, x: s.x, z: s.z, y: s.y ?? 0 }); // distance-culled (dense bank)
      return;
    }
    // Modest emissive so light-colored accents don't bloom out / blind.
    const accent = new THREE.MeshStandardMaterial({ color: s.color, emissive: s.color, emissiveIntensity: 0.32 });
    const dark = new THREE.MeshStandardMaterial({ color: 0x14171f, roughness: 0.55, metalness: 0.4 });
    const feltMat = feltMaterial(s.color); // baize with a fine fabric nap (normal-mapped)

    if (s.kind === "slot" && s.id.startsWith("plinko")) {
      // Bespoke upright Plinko pegboard (the in-world ball drop rides these pegs).
      const back = new THREE.Mesh(new THREE.BoxGeometry(1.9, 1.9, 0.08), dark);
      back.position.set(0, 1.5, -0.02); back.castShadow = true;
      const pedestal = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.55, 0.5), dark);
      pedestal.position.y = 0.28; pedestal.castShadow = true;
      const tray = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.06, 0.16), dark);
      tray.position.set(0, 0.58, 0.06);
      const topper = new THREE.Mesh(new THREE.BoxGeometry(1.95, 0.3, 0.3), accent);
      topper.position.y = 2.6;
      group.add(back, pedestal, tray, topper);
      // 36-peg triangle: row r's pegs at the ball's possible hit points.
      const pegGeo = new THREE.CylinderGeometry(0.022, 0.022, 0.1, 8);
      const pegMat = new THREE.MeshStandardMaterial({ color: 0xb9bcc4, roughness: 0.35, metalness: 0.8 });
      for (let r = 0; r < PLINKO_ROWS; r++) for (let m = 0; m <= r; m++) {
        const peg = new THREE.Mesh(pegGeo, pegMat);
        peg.rotation.x = Math.PI / 2;
        peg.position.set((m - r / 2) * PLINKO_PITCH, PLINKO_TOP - r * PLINKO_DY, 0.07);
        group.add(peg);
      }
      // 9 bucket slots under the bottom row (dividers at the half-pitch boundaries).
      const divGeo = new THREE.BoxGeometry(0.025, 0.24, 0.14);
      for (let d = 0; d <= 9; d++) {
        const div = new THREE.Mesh(divGeo, pegMat);
        div.position.set((d - 4.5) * PLINKO_PITCH, 0.72, 0.06);
        group.add(div);
      }
    } else if (s.kind === "slot") {
      const cab = new THREE.Mesh(new THREE.BoxGeometry(1.4, 2.1, 1.0), dark);
      cab.position.y = 1.05; cab.castShadow = true;
      // Dark reel window with three spinning reel drums + a glowing accent frame.
      const win = new THREE.Mesh(new THREE.BoxGeometry(1.05, 0.86, 0.05), new THREE.MeshStandardMaterial({ color: 0x05060a }));
      win.position.set(0, 1.35, 0.5);
      const reelTex = slotReelTexture();
      const drumMat = new THREE.MeshStandardMaterial({ map: reelTex, emissive: 0xffffff, emissiveMap: reelTex, emissiveIntensity: 0.3, roughness: 0.6 });
      const drums: THREE.Object3D[] = [];
      for (let r = 0; r < 3; r++) {
        const holder = new THREE.Group();           // orient the drum axis horizontal
        holder.rotation.z = Math.PI / 2;
        holder.position.set(-0.3 + r * 0.3, 1.35, 0.52);
        holder.userData.noMerge = true;             // spins at runtime
        const drum = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.15, 0.27, 24), drumMat);
        drum.rotation.y = Math.random() * Math.PI * 2;
        drum.userData.spin = 5 + Math.random() * 4;
        holder.add(drum); group.add(holder); drums.push(drum);
      }
      const topper = new THREE.Mesh(new THREE.BoxGeometry(1.45, 0.35, 1.05), accent);
      topper.position.y = 2.35;
      // Marquee chase bulbs across the topper front.
      const bulbMat = new THREE.MeshStandardMaterial({ color: s.color, emissive: s.color, emissiveIntensity: 1.4 });
      const bulbs: THREE.Mesh[] = [];
      for (let i = 0; i < 8; i++) {
        const b = new THREE.Mesh(new THREE.SphereGeometry(0.045, 8, 8), bulbMat);
        b.position.set(-0.62 + i * (1.24 / 7), 2.35, 0.56);
        b.userData.noMerge = true;                  // chase visibility
        group.add(b); bulbs.push(b);
      }
      group.add(cab, win, topper);
      this.machines.push({ drums, bulbs, phase: Math.random() * 6, sid: s.id, floor: s.floor ?? 0 });
    } else if (s.kind === "table") {
      const wood = new THREE.MeshStandardMaterial({ color: 0x6b4a1e, roughness: 0.4, metalness: 0.7 });
      const id = s.id;
      if (id === "craps") {
        // Rounded-rectangle craps table with a padded rail + two dice on the felt.
        const felt = new THREE.Mesh(new THREE.BoxGeometry(3.6, 0.2, 2.0), feltMat);
        felt.position.y = 0.95;
        for (const [lx, lz, sx, sz] of [[0, 1.05, 3.8, 0.18], [0, -1.05, 3.8, 0.18], [1.9, 0, 0.18, 2.3], [-1.9, 0, 0.18, 2.3]] as const) {
          const rail = new THREE.Mesh(new THREE.BoxGeometry(sx, 0.18, sz), wood);
          rail.position.set(lx, 1.08, lz); group.add(rail);
        }
        const base = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.9, 1.4), dark);
        base.position.y = 0.47; base.castShadow = true;
        // (No decorative dice — the in-world game rolls real animated dice here.)
        group.add(base, felt);
      } else if (id.startsWith("blackjack")) {
        // Oval blackjack felt with a wood rail + a curved chip tray on the dealer side.
        const felt = new THREE.Mesh(new THREE.CylinderGeometry(1.2, 1.2, 0.22, 36), feltMat);
        felt.scale.x = 1.5; felt.position.y = 0.95;
        const rim = new THREE.Mesh(new THREE.TorusGeometry(1.2, 0.12, 14, 36), wood);
        rim.rotation.x = Math.PI / 2; rim.scale.x = 1.5; rim.position.y = 1.05;
        const tray = new THREE.Mesh(new THREE.TorusGeometry(0.5, 0.06, 8, 24, Math.PI), dark);
        tray.rotation.x = Math.PI / 2; tray.position.set(0, 1.07, -0.55);
        const base = new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.7, 0.95, 18), dark);
        base.position.y = 0.47; base.castShadow = true;
        group.add(base, felt, rim, tray);
      } else if (id === "poker" || id === "pokertourney") {
        // Oval poker table with a padded rail.
        const felt = new THREE.Mesh(new THREE.CylinderGeometry(1.5, 1.5, 0.22, 36), feltMat);
        felt.scale.x = 1.6; felt.position.y = 0.95;
        const rim = new THREE.Mesh(new THREE.TorusGeometry(1.5, 0.13, 14, 36), wood);
        rim.rotation.x = Math.PI / 2; rim.scale.x = 1.6; rim.position.y = 1.04;
        const base = new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.7, 0.95, 18), dark);
        base.position.y = 0.47; base.castShadow = true;
        group.add(base, felt, rim);
      } else {
        // Generic rectangular card table.
        const felt = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.2, 1.5), feltMat);
        felt.position.y = 0.95;
        const rim = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.14, 1.7), wood);
        rim.position.y = 0.9;
        const base = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.9, 0.9), dark);
        base.position.y = 0.47; base.castShadow = true;
        group.add(base, rim, felt);
      }
    } else if (s.kind === "wheel") {
      const base = new THREE.Mesh(new THREE.CylinderGeometry(0.6, 0.9, 0.9, 22), dark);
      base.position.y = 0.45; base.castShadow = true;
      // Spokes so the spin is legible; the wheel disk rotates in attract mode.
      const wheel = new THREE.Mesh(new THREE.CylinderGeometry(1.5, 1.5, 0.3, 44), dark);
      wheel.position.y = 0.95;
      for (let i = 0; i < 8; i++) {
        const spoke = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.06, 0.05), accent);
        spoke.rotation.y = (i / 8) * Math.PI * 2; spoke.position.y = 0.18;
        wheel.add(spoke);
      }
      wheel.userData.noMerge = true;
      wheel.userData.spin = 1.4 + Math.random() * 0.6;
      const ring = new THREE.Mesh(new THREE.TorusGeometry(1.5, 0.14, 14, 44), accent);
      ring.rotation.x = Math.PI / 2; ring.position.y = 1.0;
      const hub = new THREE.Mesh(new THREE.ConeGeometry(0.3, 0.7, 18), accent);
      hub.position.y = 1.4;
      group.add(base, wheel, ring, hub);
      this.machines.push({ drums: [wheel], bulbs: [], phase: 0, floor: s.floor ?? 0 });
    } else {
      // Interactable fixtures — ATM / kiosk / desk / terminal / wall TV.
      const metal = new THREE.MeshStandardMaterial({ color: 0x1b1f2a, roughness: 0.5, metalness: 0.55 });
      if (s.kind === "tv") {
        const frame = new THREE.Mesh(new THREE.BoxGeometry(2.0, 1.2, 0.12), metal);
        frame.position.y = 2.1;
        const screen = new THREE.Mesh(new THREE.BoxGeometry(1.84, 1.04, 0.04), accent);
        screen.position.set(0, 2.1, 0.07);
        group.add(frame, screen);
      } else if (s.kind === "desk") {
        const counter = new THREE.Mesh(new THREE.BoxGeometry(2.6, 1.1, 1.0), dark);
        counter.position.y = 0.55; counter.castShadow = true;
        const top = new THREE.Mesh(new THREE.BoxGeometry(2.85, 0.1, 1.2), metal);
        top.position.y = 1.12;
        const screen = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.5, 0.05), accent);
        screen.position.set(0.7, 1.45, 0); screen.rotation.x = -0.3;
        group.add(counter, top, screen);
      } else {
        const body = new THREE.Mesh(new THREE.BoxGeometry(1.1, 1.7, 0.6), metal);
        body.position.y = 0.85; body.castShadow = true;
        const base = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.2, 0.72), dark);
        base.position.y = 0.1;
        const screen = new THREE.Mesh(new THREE.BoxGeometry(0.85, 0.6, 0.05), accent);
        screen.position.set(0, 1.42, 0.32); screen.rotation.x = -0.25;
        group.add(base, body, screen);
        if (s.kind === "atm") {
          const slot = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.06, 0.04), accent);
          slot.position.set(0, 0.92, 0.32);
          group.add(slot);
        }
      }
    }

    const sign = makeNameSprite(`${s.emoji} ${s.label}`);
    sign.position.y = s.kind === "slot" ? 3.1 : 2.5;
    group.add(sign);

    this.scene.add(group);
  }


  /** A clear walkable point inside one room (avoids stations + wall colliders). */
  /** Pick a loiter target for a wandering NPC. Waitresses/bartenders hover near
   *  the bars (then occasionally roam to find patrons to offer a beer); everyone
   *  else gravitates to a game/entrypoint in their room. Sets n.dwellYaw so they
   *  face what they parked at. Falls back to a random open point. */
  npcPickScratch = new THREE.Vector3();




  /** Precompute a trigger box just inside each exterior doorway (from layout). */
  buildExitZones() {
    const depth = 2.4;
    for (const w of WALLS) {
      const horizontal = w.z1 === w.z2;
      const fixed = horizontal ? w.z1 : w.x1;
      const floor = w.floor ?? 0;
      for (const d of w.doors ?? []) {
        if (!d.exterior) continue;
        // Push the zone inward (toward world center) from the perimeter wall.
        const inward = fixed >= 0 ? -depth : depth;
        if (horizontal) {
          this.exitZones.push({
            minX: d.start, maxX: d.end,
            minZ: Math.min(fixed, fixed + inward), maxZ: Math.max(fixed, fixed + inward), floor, top: Infinity,
          });
        } else {
          this.exitZones.push({
            minX: Math.min(fixed, fixed + inward), maxX: Math.max(fixed, fixed + inward),
            minZ: d.start, maxZ: d.end, floor, top: Infinity,
          });
        }
      }
    }
  }

  updateExitZone() {
    const inside = this.exitZones.some((z) =>
      z.floor === this.currentFloor
      && this.pos.x > z.minX && this.pos.x < z.maxX
      && this.pos.z > z.minZ && this.pos.z < z.maxZ);
    if (inside && !this.inExitZone) this.opts.onExitRequest?.();
    this.inExitZone = inside;
  }

  // ── Input ───────────────────────────────────────────────────────────────
  attachInput() {
    window.addEventListener("keydown", this.onKeyDown);
    window.addEventListener("keyup", this.onKeyUp);
    const el = this.renderer.domElement;
    el.style.touchAction = "none";
    el.addEventListener("pointerdown", this.onPointerDown);
    el.addEventListener("pointermove", this.onPointerMove);
    el.addEventListener("pointerup", this.onPointerUp);
    el.addEventListener("pointercancel", this.onPointerUp);
    el.addEventListener("wheel", this.onWheel, { passive: false }); // toss power
    // Desktop: pointer-lock mouselook (smooth, no drag). Touch keeps drag-look.
    window.addEventListener("mousemove", this.onMouseMove);
  }

  isPointerLocked(): boolean {
    return document.pointerLockElement === this.renderer.domElement;
  }
  onMouseMove = (e: MouseEvent) => {
    if (!this.isPointerLocked()) return; // unlocked → drag handler (onPointerMove) drives look
    if (bathrooms.isAimingToss(this)) { bathrooms.aimToss(this, e.movementX); return; } // mouse aims the toss
    this.yaw -= e.movementX * LOOK_SENS;
    this.pitch = THREE.MathUtils.clamp(this.pitch + e.movementY * LOOK_SENS, PITCH_MIN, PITCH_MAX);
  };

  onWheel = (e: WheelEvent) => {
    if (!bathrooms.isAimingToss(this)) return;
    e.preventDefault();
    bathrooms.powerToss(this, e.deltaY);
  };

  /** Release the mouse so React overlays (games, bank, war table…) get the cursor. */
  exitPointerLock() { if (this.isPointerLocked()) document.exitPointerLock(); }

  onKeyDown = (e: KeyboardEvent) => {
    // Typing in a UI field (chat, bet input): keys are for the field, not movement.
    // keyup is NOT guarded so a key held before focusing can't get stuck "down".
    const t = e.target as HTMLElement | null;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
    if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", " "].includes(e.key)) e.preventDefault();
    const k = e.key.toLowerCase();
    if (k === "f" && !this.keys.has("f")) elevators.toggleNearestDoor(this); // grab/close a door
    this.keys.add(k);
  };
  onKeyUp = (e: KeyboardEvent) => this.keys.delete(e.key.toLowerCase());

  onPointerDown = (e: PointerEvent) => {
    // Mid-toss, a click/tap launches the towel (already aiming) instead of looking.
    if (bathrooms.isAimingToss(this)) { bathrooms.launchToss(this); return; }
    // Mouse: grab pointer lock for smooth mouselook (best-effort — falls back to
    // drag if lock is unavailable, e.g. blocked in an iframe). Touch: drag-look.
    if (e.pointerType === "mouse" && !this.isPointerLocked()) {
      this.renderer.domElement.requestPointerLock?.();
    }
    this.dragId = e.pointerId; this.lastDragX = e.clientX; this.lastDragY = e.clientY;
  };
  onPointerMove = (e: PointerEvent) => {
    if (this.isPointerLocked()) return; // locked → onMouseMove drives look
    if (this.dragId !== e.pointerId) return;
    if (bathrooms.isAimingToss(this)) { bathrooms.aimToss(this, e.clientX - this.lastDragX); this.lastDragX = e.clientX; return; }
    this.yaw -= (e.clientX - this.lastDragX) * LOOK_SENS;
    // Vertical pan: clamp so you can look up at the ceiling/upper floor and down
    // at the floor without flipping the camera.
    this.pitch = THREE.MathUtils.clamp(this.pitch + (e.clientY - this.lastDragY) * LOOK_SENS, PITCH_MIN, PITCH_MAX);
    this.lastDragX = e.clientX;
    this.lastDragY = e.clientY;
  };
  onPointerUp = (e: PointerEvent) => { if (this.dragId === e.pointerId) this.dragId = null; };

  setJoystick(x: number, y: number) { this.joy.x = x; this.joy.y = y; }

  // ── Public API used by the React shell ──────────────────────────────────
  setLocalLook(look: Partial<AvatarLook>) {
    const nude = this.look?.nude ?? false; // preserve an in-world nudity toggle across look edits
    this.look = normalizeLook(look); this.look.nude = nude;
    stripclub.rebuildLocalAvatar(this);
  }

  /** Build the local avatar from this.look, applying the gendered bare-skin treatment
   *  when nude (strip-club nudity toggle; female = bare breasts, male = full nudity). */
  makeLocalAvatar(): THREE.Group {
    const a = buildAvatar(this.look);
    this.localJiggle = undefined;
    this.localClothedBulge = undefined;
    a.traverse((o) => { if ((o as THREE.Mesh).isMesh && o.userData.maleBulge && !this.localClothedBulge) this.localClothedBulge = o as THREE.Mesh; });
    if (this.look.nude) {
      const skinColor = SKINS[this.look.skin ?? 0]?.color ?? 0xd6a06b;
      this.localJiggle = addToplessExtras(a, skinColor, (this.look.gender ?? "male") === "male", true, this.look);
    }
    return a;
  }



  setPlayingStation(id: string | null) { this.playingStation = id; }

  getLocalPose(): LocalPose {
    const now = this.clock.getElapsedTime();
    const vice = this.viceGesture && now < this.viceGesture.until ? this.viceGesture.type : null;
    const emote = this.emote && now < this.emote.until ? this.emote.id : null;
    // Only broadcast an alarm WE pulled (not one we mirrored from someone else) so
    // the effect doesn't relay-echo between clients into a perpetual alarm.
    const alarm = now < this.originAlarmUntil ? this.originAlarmZone : null;
    return {
      x: round2(this.pos.x), z: round2(this.pos.z), ry: round2(this.bodyYaw),
      floor: this.currentFloor, y: round2(this.posY),
      anim: this.moving ? "walk" : "idle", vice, emote, station: this.playingStation,
      dance: this.currentDance, alarm,
      act: stripclub.localAct(this), striproom: this.localStripRoom,
      nude: this.isLocalNude(), arousal: round2(this.patronArousal),
      kart: this.kartSim !== null,
      kart_idx: Math.max(0, this.kartIdx),
    };
  }




  /** Nearest engageable roaming stripper on the current floor (E to get a dance). */
  pendingRoamerAt = 0;






  /** Show a remote player's canned comment as a speech bubble over their avatar. */
  showRemoteComment(pid: string, text: string) {
    const rec = this.remotes.get(pid);
    if (!rec) return;
    if (rec.commentSprite) { rec.group.remove(rec.commentSprite); disposeGroup(rec.commentSprite); }
    const sprite = makeNameSprite(text);
    sprite.position.y = 3.0;
    rec.commentSprite = sprite;
    rec.commentUntil = this.clock.getElapsedTime() + 2.6;
    rec.group.add(sprite);
  }

  /** Your own chat balloon — called directly on send (instant feedback, no
   *  round-trip) and again by the server echo (harmless refresh). */
  showLocalChatBubble(text: string) {
    const until = this.clock.getElapsedTime() + Math.min(8, 3 + text.length * 0.05);
    if (this.localChatSprite) { this.avatar.remove(this.localChatSprite); disposeGroup(this.localChatSprite); }
    const sprite = makeBubbleSprite(text);
    sprite.position.y = 3.0;
    this.localChatSprite = sprite;
    this.localChatUntil = until;
    this.avatar.add(sprite);
  }

  /** Proximity-chat line as a speech balloon over the sender — including yourself
   *  (the server echoes your own line back, which doubles as send confirmation).
   *  Reuses the remote comment sprite slot so expiry/disposal is shared. */
  showChatBubble(pid: string, text: string) {
    if (pid === this.myPid) { this.showLocalChatBubble(text); return; }
    const until = this.clock.getElapsedTime() + Math.min(8, 3 + text.length * 0.05);
    const rec = this.remotes.get(pid);
    if (!rec) return;
    if (rec.commentSprite) { rec.group.remove(rec.commentSprite); disposeGroup(rec.commentSprite); }
    const sprite = makeBubbleSprite(text);
    sprite.position.y = 3.0;
    rec.commentSprite = sprite;
    rec.commentUntil = until;
    rec.group.add(sprite);
  }



































  inStripClub = false;


  /** Apply a substance visual FX class to the canvas container element.
   *  Pass null to clear all substance FX. Respects the reduceSubstanceFx toggle. */
  applySubstanceFx(fxClass: string | null) {
    if (this.substanceFxClass) this.container.classList.remove(this.substanceFxClass);
    this.substanceFxClass = fxClass ?? "";
    if (fxClass && !this.reduceSubstanceFx) this.container.classList.add(fxClass);
  }

  /** Toggle "reduce substance visual effects" accessibility mode. Effects stay active
   *  in terms of gameplay but the heavy shaders are swapped for mild color grades. */
  setReduceSubstanceFx(reduce: boolean) {
    this.reduceSubstanceFx = reduce;
    // Re-apply (or remove) the current class when the toggle flips.
    if (this.substanceFxClass) {
      if (reduce) this.container.classList.remove(this.substanceFxClass);
      else this.container.classList.add(this.substanceFxClass);
    }
  }

  /** Apply a withdrawal screen-shake effect to the canvas container. */
  triggerWithdrawalShake() {
    this.container.classList.add("sub-withdrawal");
    window.setTimeout(() => this.container.classList.remove("sub-withdrawal"), 1400);
  }

  /** Flash the OD screen — called locally before the medbay overlay appears. */
  triggerOdFlash() {
    this.container.classList.add("sub-od-flash");
    window.setTimeout(() => this.container.classList.remove("sub-od-flash"), 800);
  }

  getCurrentFloor(): number { return this.currentFloor; }

  /** Last frame's GPU draw calls + triangles (whole frame, incl. post-processing).
   *  Drives the dev perf overlay so optimizations can be measured, not guessed. */
  perfSimMs = 0;    // smoothed ms/frame in the step/update logic
  perfSubmitMs = 0; // smoothed ms/frame issuing the render (CPU side only)

/** DEV: break the frame's draw calls down by what is producing them.
   *
   *  The HUD says how many draws there are; this says WHERE they come from,
   *  which is the part that decides what's worth optimising. Counts only what
   *  would actually be submitted this frame — visible, and inside the camera
   *  frustum — so it matches the HUD's number rather than the scene's contents.
   *
   *  Call window.__ceCensus() from the console. */
  census(detail = false): Record<string, number> {
    const frustum = new THREE.Frustum().setFromProjectionMatrix(
      new THREE.Matrix4().multiplyMatrices(this.camera.projectionMatrix, this.camera.matrixWorldInverse),
    );
    const out: Record<string, number> = {};
    const bump = (k: string, n = 1) => { out[k] = (out[k] ?? 0) + n; };
    const drawable = (o: THREE.Object3D) =>
      (o as THREE.Mesh).isMesh || (o as THREE.Points).isPoints || (o as THREE.Sprite).isSprite;

    for (const root of [this.scene, this.labelScene]) {
      root.traverseVisible((o) => {
        if (!drawable(o)) return;
        const m = o as THREE.Mesh;
        // Sprites share a unit geometry with no meaningful bounding sphere, so
        // the mesh test below skips them entirely and every visible sprite gets
        // counted wherever you stand — which is why this reported a flat 107
        // inside and outside. Test them on position instead.
        if ((o as THREE.Sprite).isSprite) {
          if (!frustum.containsPoint(o.getWorldPosition(new THREE.Vector3()))) return;
        } else if (m.frustumCulled !== false && m.geometry?.boundingSphere && !frustum.intersectsObject(m)) {
          return;
        }
        let kind = "other";
        if ((o as THREE.Sprite).isSprite) kind = "sprite/label";
        else if ((o as THREE.Points).isPoints) kind = "points";
        else if (o.userData.mergedStatic) kind = "merged static";
        else {
          for (let p: THREE.Object3D | null = o; p; p = p.parent) {
            if (p.userData.parts) { kind = "avatar part"; break; }
            if (p.userData.fire) { kind = "fire"; break; }
            if (p.userData.alarmLens) { kind = "alarm"; break; }
            if (p.userData.noMerge) { kind = "noMerge"; break; }
          }
          if (kind === "other") {
            const mat = m.material as THREE.Material | undefined;
            if (mat && (mat as { transparent?: boolean }).transparent) kind = "transparent";
          }
        }
        if (detail) {
          // Key by what a fix would target: the material behind the draw. Merged
          // buckets are one-per-material, and unmerged opaques are usually many
          // props sharing one — either way the material names the culprit.
          const mat = (Array.isArray(m.material) ? m.material[0] : m.material) as
            (THREE.Material & { color?: THREE.Color; name?: string }) | undefined;
          const tag = mat
            ? `${mat.name || mat.type}${mat.color ? "#" + mat.color.getHexString() : ""}`
            : "no-material";
          bump(`${kind} · ${tag}`);
        }
        bump(kind);
        bump("TOTAL");
      });
    }
    const rows = Object.entries(out).sort((a, b) => b[1] - a[1]);
    return Object.fromEntries(detail ? rows.slice(0, 30) : rows);
  }

  getRenderStats(): RenderStats {
    const r = this.renderer.info.render;
    const m = this.renderer.info.memory;
    return {
      calls: r.calls, triangles: r.triangles,
      programs: this.renderer.info.programs?.length ?? 0,
      geometries: m.geometries, textures: m.textures,
      simMs: this.perfSimMs, submitMs: this.perfSubmitMs,
      heading: this.compassHeading(),
    };
  }

  /** The cardinal direction the avatar faces, for the dev HUD. Map convention:
   *  +z = North (toward the casino), +x = East (eastbound boulevard traffic),
   *  -z = South (the side street runs south), -x = West. The avatar faces bodyYaw
   *  where forward = (sin, 0, cos), so bodyYaw 0 = North and π/2 = East. */
  compassHeading(): string {
    const dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
    return dirs[((Math.round(this.bodyYaw / (Math.PI / 4)) % 8) + 8) % 8];
  }











  // ── In-world Mines: a 24-tile brass minefield laid on the felt ────────────
  // Stateful board (not a one-shot tableAnim): tiles flip via setMinesTile and a
  // gold cursor frame tracks the keyboard selection. 5-column grid, index order
  // matching the 2D client (row 4 has 4 tiles).
  minesBoard: {
    group: THREE.Group; tiles: THREE.Mesh[]; cursor: THREE.Mesh;
    safeMats: THREE.Material[]; mineMats: THREE.Material[]; junk: { dispose: () => void }[];
  } | null = null;

  static minesTileXZ(idx: number): [number, number] {
    return [((idx % 5) - 2) * 0.28, (Math.floor(idx / 5) - 2) * 0.28];
  }







  applySnapshot(players: FloorPlayer[], youPid: string, strippers?: StripperRec[], trafficT?: number) {
    this.myPid = youPid;
    if (typeof trafficT === "number") { this.trafficBaseT = trafficT; this.trafficBaseAt = this.clock.getElapsedTime(); }
    if (strippers) {
      this.lastRoster.clear();
      for (const s of strippers) this.lastRoster.set(s.sid, s);
    }
    const seen = new Set<string>();
    const takenKarts = new Set<number>(); // pit slots remotes are out driving
    for (const p of players) {
      if (p.pid === youPid) continue;
      seen.add(p.pid);
      const nude = !!p.nude;
      const look = normalizeLook(p.look); look.nude = nude; // mirror makeLocalAvatar
      // Body fields are part of the identity: a gender/nudity/anatomy change must
      // rebuild the avatar (bare meshes ≠ clothed). Fold them into the key.
      const lookKey = `${look.skin}.${look.hair}.${look.shirt}.${look.pants}.${look.hat}`
        + `.${look.gender}.${nude ? 1 : 0}.${round2(look.penisLen ?? 0.5)}.${round2(look.penisGirth ?? 0.5)}`
        + `.${round2(look.ballsSize ?? 0.5)}.${round2(look.breastSize ?? 0.5)}.${round2(look.tightness ?? 0.5)}`;
      let rec = this.remotes.get(p.pid);
      if (!rec || rec.lookKey !== lookKey) {
        if (rec) { this.clearPartner(rec); this.scene.remove(rec.group); disposeGroup(rec.group); }
        const group = buildAvatar(look);
        group.position.set(p.x, 0, p.z);
        // Bare-skin + anatomy when nude (same treatment as the local avatar); else
        // capture the clothed bulge so arousal can tent it.
        let jiggle: THREE.Object3D[] | undefined;
        let clothedBulge: THREE.Mesh | undefined;
        if (nude) {
          const skinColor = SKINS[look.skin ?? 0]?.color ?? 0xd6a06b;
          jiggle = addToplessExtras(group, skinColor, (look.gender ?? "male") === "male", true, look);
        } else {
          group.traverse((o) => { if ((o as THREE.Mesh).isMesh && o.userData.maleBulge && !clothedBulge) clothedBulge = o as THREE.Mesh; });
        }
        // Floating nametag so REAL players stand out from the NPC crowd: a person icon
        // + their name, raised above the head and drawn on top (depthTest off) so it's
        // readable even when other avatars are in front.
        const tag = makeNameSprite(`👤 ${p.name}`);
        tag.position.y = 2.5;
        const tm = tag.material as THREE.SpriteMaterial;
        tm.depthTest = false; tm.depthWrite = false; tag.renderOrder = 999;
        group.add(tag);
        this.scene.add(group);
        rec = {
          group, tag, target: new THREE.Vector3(p.x, p.y ?? 0, p.z), targetRy: p.ry,
          anim: p.anim, phase: 0, lookKey, name: p.name,
          floor: p.floor ?? 0, baseY: p.y ?? 0, targetY: p.y ?? 0, viceUntil: 0, emoteUntil: 0,
          dance: p.dance ?? null, act: null, nude, arousal: p.arousal ?? 0, jiggle, clothedBulge,
        };
        this.remotes.set(p.pid, rec);
      }
      rec.floor = p.floor ?? 0;
      rec.dance = p.dance ?? null;
      rec.nude = nude;
      rec.arousal = p.arousal ?? 0;
      // Kart under a riding remote (lazy build; removed when they dismount).
      // Painted in the pit slot's own colour so a grid reads as four distinct
      // karts instead of a row of identical grey ones.
      const kIdx = Math.max(0, Math.min(KART_COLORS.length - 1, Math.round(p.kart_idx ?? 0)));
      if (p.kart) takenKarts.add(kIdx);
      if (p.kart && rec.kartMesh && rec.kartIdx !== kIdx) {
        // They swapped slots (dismount + remount inside one snapshot gap).
        rec.group.remove(rec.kartMesh); disposeGroup(rec.kartMesh); rec.kartMesh = undefined;
      }
      if (p.kart && !rec.kartMesh) {
        rec.kartMesh = makeRideKart(KART_COLORS[kIdx]);
        // The local rider seats its avatar 0.32 above the broadcast y and its
        // kart 0.14 above it, so measured from the avatar's origin the kart
        // hangs 0.18 DOWN. stepRemotes adds the matching +0.32 seat lift, which
        // together put a remote's kart exactly where its driver sees it.
        rec.kartMesh.position.y = KART_RIDE_HEIGHT - KART_SEAT_LIFT;
        rec.kartIdx = kIdx;
        rec.group.add(rec.kartMesh);
      } else if (!p.kart && rec.kartMesh) {
        rec.group.remove(rec.kartMesh); disposeGroup(rec.kartMesh); rec.kartMesh = undefined;
        rec.kartIdx = undefined;
      }
      // Strip-club act: pair (or unpair) a synced partner stripper with this remote.
      rec.act = p.act ?? null;
      if (rec.act && rec.act.kind) this.ensurePartner(rec, rec.act);
      else if (rec.partner) this.clearPartner(rec);
      // Mirror a remote's drink/smoke gesture (start once per gesture).
      if (p.vice && rec.viceUntil <= this.clock.getElapsedTime()) {
        rec.viceUntil = this.clock.getElapsedTime() + (p.vice === "drink" ? 2.6 : 3.0);
        const parts = rec.group.userData.parts as { rightArm: THREE.Object3D } | undefined;
        if (parts?.rightArm && !rec.viceProp) { rec.viceProp = makeViceProp(p.vice); parts.rightArm.add(rec.viceProp); }
      }
      // Mirror a remote's emote (start once per emote).
      if (p.emote && rec.emoteUntil <= this.clock.getElapsedTime()) {
        rec.emoteUntil = this.clock.getElapsedTime() + EMOTE_DUR;
        rec.emoteId = p.emote;
      }
      // Mirror a remote's fire-alarm pull — light that building's strobes + horn
      // (guarded so it only fires once per pull; observed alarms aren't re-broadcast).
      if (p.alarm) this.observeRemoteAlarm(p.alarm);
      // Players "at" a station are seated around that table so the floor looks
      // alive and you can see which tables are busy. Otherwise they walk freely.
      const st = stationById(p.station);
      if (st) {
        const seat = seatTransform(st, p.pid);
        rec.target.set(seat.x, 0, seat.z);
        rec.targetRy = seat.ry;
        rec.targetY = floorBaseY(st.floor ?? 0);
        rec.anim = "idle";
      } else {
        rec.target.set(p.x, 0, p.z);
        rec.targetRy = p.ry;
        rec.targetY = p.y ?? 0;
        rec.anim = p.anim;
      }
    }
    for (const [pid, rec] of this.remotes) {
      if (!seen.has(pid)) {
        this.clearPartner(rec);
        this.scene.remove(rec.group);
        disposeGroup(rec.group);
        this.remotes.delete(pid);
      }
    }
    // A kart someone is driving must not ALSO be sitting in its pit bay. The
    // local rider's kart moves because we drive that very mesh; a remote's is a
    // rebuilt copy, so hide the parked original for as long as they're out on it.
    if (kartWorld) {
      for (let i = 0; i < kartWorld.pitKarts.length; i++) {
        kartWorld.pitKarts[i].visible = i === this.kartIdx || !takenKarts.has(i);
      }
    }
    if (strippers) stripclub.applyRoamers(this, strippers);
  }


  /** Build (or keep) the synced partner stripper for a remote performer. The look comes
   *  from the shared roster so she matches on every screen. Bare-skin + jiggle bits when
   *  the act is nude. Per-frame placement/posing happens in stepRemotes. */
  ensurePartner(rec: RemoteRec, act: ActPose) {
    if (rec.partner && rec.partner.sid === act.sid) return;
    if (rec.partner) this.clearPartner(rec);
    const r = this.lastRoster.get(act.sid);
    const look = normalizeLook(r?.look ?? { skin: 2, hair: 4, pants: 1 });
    const group = buildAvatar(look, { shadows: false });
    let jiggle: THREE.Object3D[] | undefined;
    if (act.nude || act.kind === "hookup" || act.kind === "bj" || act.kind === "male_sex" || act.kind === "spill") {
      jiggle = addToplessExtras(group, SKINS[look.skin ?? 0]?.color ?? 0xd6a06b, !!r?.male, true);
    }
    this.scene.add(group);
    rec.partner = { group, jiggle, sid: act.sid, phase: 0 };
  }
  clearPartner(rec: RemoteRec) {
    if (rec.partner) { this.scene.remove(rec.partner.group); disposeGroup(rec.partner.group); rec.partner = undefined; }
    if (rec.commentSprite) { rec.group.remove(rec.commentSprite); disposeGroup(rec.commentSprite); rec.commentSprite = undefined; }
  }

  /** How many remote players are currently at a given station id. */
  occupancy(stationId: string): number {
    let n = 0;
    for (const rec of this.remotes.values()) if (rec.anim === "idle" && near(rec.target, stationId)) n++;
    return n;
  }

  // ── Per-frame update ────────────────────────────────────────────────────
  frame() {
    if (this.disposed) return;
    const tSim = performance.now();
    this.renderer.info.reset(); // start a fresh per-frame draw-call/triangle count
    // The ONE place time advances. Every clock.getElapsedTime() read for the
    // rest of this frame returns the instant stamped here.
    const dt = Math.min(this.clock.tick(), 0.05);
    elevators.updateElevatorSystem(this, dt);
    this.actSpotlight = null; // re-set this frame by any open-floor act (lap/face spill), read by the crowd
    this.actCam = null;       // re-set this frame by an intimate act → camera frames the stripper
    this.beingLed = null;     // re-set this frame by a leading stripper → auto-walk alongside her
    this.stepLocal(dt);
    this.stepRemotes(dt);
    stripclub.stepRoamers(this, dt);
    npcs.stepNpcs(this, dt);
    fx.stepDancers(this, dt);
    stripclub.stepStripperDancers(this, dt);
    fx.stepBartender(this, dt);
    stripclub.stepSpillFx(this, dt);
    stripclub.stepBills(this, dt);
    this.actPhase = (this.actPhase + dt * 1.6) % 1; // local act grind/thrust clock (broadcast in the pose)
    stripclub.updateStripRoom(this);
    elevators.stepDoors(this, dt);
    this.stepStripDoors(dt);
    this.updateAlarm();
    this.updateClubAudio();
    // PERF: soundscape target scan (all stations + ped signals) at ~10 Hz —
    // the audio layer has its own gain smoothing, so it sounds identical.
    if (this.uiTick === 1) this.updateSoundscape();
    bathrooms.stepBathrooms(this, dt);
    machines.stepMachines(this, dt);
    machines.stepRoulette(this, dt);
    machines.stepTableAnims(this, dt);
    // PERF: the outdoor street sim (neon flicker, signal lamps, NPC cars) is
    // invisible from the fully-interior floors 1-2 (fake windows, no sightline);
    // floor 0 includes the street/courtyard and the rooftop (3) overlooks it.
    // Signals re-sync instantly on return (server traffic clock); frozen cars
    // just resume from where they were.
    const seeStreet = this.currentFloor === 0 || this.currentFloor === 3;
    if (seeStreet) traffic.stepNeon(this, this.clock.getElapsedTime());
    this.cullFloorLights();
    fx.stepFires(this, dt);
    fx.stepFountains(this, dt);
    if (seeStreet) { traffic.stepTraffic(this, dt); traffic.stepCars(this, dt); }
    this.lightCullT += dt;
    if (this.lightCullT > 0.3) { this.lightCullT = 0; this.cullRoomLights(); this.cullDetailObjects(); this.cullInteriorStatics(); this.updateEnvironment(); } // distance-cull lights + decor avatars + merged venue interiors
    fx.stepFireworks(this, dt);
    fx.stepNightclub(this, dt);
    this.motes.step(dt, this.pos.x, this.feetY + 1.6, this.pos.z);
    // Blossom falls under the open sky only — indoors it would be nonsense, and
    // the cloud is the one particle system here that pays a per-frame buffer
    // upload, so it should not be running behind a ceiling. `outdoors` is
    // maintained by updateEnvironment() just above at 3 Hz, which is far more
    // often than anyone crosses a threshold.
    //
    // It also answers to the same "Dust & atmosphere" switch as the motes: it's
    // the same kind of thing (airborne particles you can turn off), it's the same
    // kind of cost, and a player who has decided they don't want specks in the
    // air should not have to find a second toggle to say so again.
    if (this.petals) {
      this.petals.setEnabled(this.outdoors && this.quality.motes);
      this.petals.step(dt, this.pos.x, this.feetY + 1.6, this.pos.z);
    }
    camera.updateCamera(this, false);
    this.cinemaZoom = Math.max(0, this.cinemaZoom - dt * 1.0); // decays unless an act re-raises it next frame
    this.cinemaShake = Math.max(0, this.cinemaShake - dt * 1.6); // climax shake fades out
    this.stepDynRes(dt);
    // Shadow depth pass only while the player (the sole moving caster) moves —
    // and even then at 30 Hz, not every frame (a full depth re-render per
    // walking frame was a sustained walk-only cost; half-rate is imperceptible
    // for a soft 1k map) — plus a 4 Hz heartbeat so elevator/door/stall motion
    // never looks frozen for long.
    this.shadowT += dt;
    if (this.renderer.shadowMap.enabled && ((this.moving && this.shadowT >= 1 / 30) || this.shadowT >= 0.25)) {
      // Re-centre the follow box on the same cadence as the depth pass — moving
      // the frustum without re-rendering the map would just slide a stale
      // depth buffer around under the scene.
      this.updateShadowFrustum();
      this.renderer.shadowMap.needsUpdate = true;
      this.shadowT = 0;
    }
    // Split the frame into simulation vs render SUBMISSION so the perf HUD can
    // say which side is the problem instead of leaving it to be guessed at.
    // Neither number includes GPU execution — the driver runs that asynchronously
    // — so when both are small and the framerate still isn't, the GPU is the wall.
    const tRender = performance.now();
    this.perfSimMs += (tRender - tSim - this.perfSimMs) * 0.1;
    this.composer.render();
    this.perfSubmitMs += (performance.now() - tRender - this.perfSubmitMs) * 0.1;
  }

  /** Classify the floor material under the player, for footstep voicing. */
  surfaceUnderfoot(): Surface {
    if (this.ridingElevator >= 0) return "metal";
    if (this.onStair) return "wood";
    const id = this.currentRoomId;
    if (!id) return "stone"; // open ground / between rooms
    if (id.startsWith("restroom") || id === "kitchen" || id === "diner") return "tile";
    if (id === "nightclub") return "wood"; // sprung dance floor
    if (id === "courtyard" || id === "golf" || id === "obsdeck" || id.startsWith("roof")) return "stone";
    return "carpet";
  }

  hasMoveInput(): boolean {
    return Math.abs(this.joy.x) + Math.abs(this.joy.y) > 0.25
      || this.keys.has("w") || this.keys.has("a") || this.keys.has("s") || this.keys.has("d")
      || this.keys.has("arrowup") || this.keys.has("arrowdown") || this.keys.has("arrowleft") || this.keys.has("arrowright");
  }

  /** Nearest sittable seat on the current floor within reach, or null. */
  nearestSeat(): SeatPoint | null {
    let best: SeatPoint | null = null, bd = 1.9;
    for (const s of SEATS) {
      if (s.floor !== this.currentFloor) continue;
      if (s.y != null && Math.abs(this.feetY - s.y) > 3) continue; // elevated strip floor: gate by height
      const d = Math.hypot(this.pos.x - s.x, this.pos.z - s.z);
      if (d < bd) { bd = d; best = s; }
    }
    return best;
  }
  sit() { if (!this.sitting) this.sitting = this.nearestSeat(); }
  stand() {
    if (!this.sitting) return;
    this.sitting = null;
    stripclub.resetLocalPose(this); // clear the seated leg/knee/torso/head (+ arm) pose
  }
  isSitting(): boolean { return !!this.sitting; }

  /** Hold the avatar in a seated pose; any movement input stands them back up. */
  stepSeated(dt: number) {
    if (this.hasMoveInput() && this.clock.getElapsedTime() > this.actGraceUntil) { this.stand(); return; } // grace: ignore leftover follow-input
    const s = this.sitting!;
    const fy = s.y ?? floorBaseY(s.floor);
    this.pos.set(s.x, 0, s.z);
    this.posY = fy; this.feetY = fy; this.currentFloor = s.floor;
    this.bodyYaw = s.ry; this.moving = false;
    this.vel.x = 0; this.vel.z = 0; // no carried momentum when we stand back up
    this.phase += dt * 1.2;
    this.leanPitch = 0; this.leanRoll = 0; this.prevBodyYaw = s.ry; // no carried lean
    const parts = this.avatar.userData.parts as SeatedParts | undefined;
    if (s.recline) {
      // Sun lounger: whole body tilted back onto the backrest, legs stretched out.
      this.avatar.position.set(s.x, fy + 0.45, s.z);
      this.avatar.rotation.set(-0.42, s.ry, 0);
      animateAvatar(this.avatar, this.phase, false);
      if (parts) {
        parts.leftLeg.rotation.x = -0.95; parts.rightLeg.rotation.x = -0.95; // legs out along the lounger
        parts.leftKnee.rotation.x = 0.32; parts.rightKnee.rotation.x = 0.32; // barely bent
        parts.torso.rotation.x = -0.12; parts.head.rotation.x = -0.22;        // ease back, gaze up
      }
    } else {
      // Seat the pelvis ON the cushion. The `lift` constants were tuned ~0.6 too
      // high (avatar floated above the seat), so drop by SEAT_DROP.
      this.avatar.position.set(s.x, fy + s.lift - SEAT_DROP, s.z);
      this.avatar.rotation.set(0, s.ry, 0);
      animateAvatar(this.avatar, this.phase, false);
      if (parts) {
        // Thighs forward (hip) + shins dropped down (knee) → a real L-shaped sit
        // instead of legs sticking straight out.
        parts.leftLeg.rotation.x = -1.45; parts.rightLeg.rotation.x = -1.45;
        parts.leftKnee.rotation.x = 1.5; parts.rightKnee.rotation.x = 1.5;
      }
    }
    this.updateViceGesture();
    this.updateEmote();
    // (The seated patron's member is driven by stepPatron, which runs every frame.)
  }




  // ── Kart races (server-owned; see activity_api _floor_race_*) ──────────────
  racePhase: "none" | "counting" | "running" = "none";
  raceLocked = false; // grid hold until GO
  racing = false;     // laps report to the server while true









  stepLocal(dt: number) {
    stripclub.stepPatron(this, dt); // member hardness/decay, runs in every player state
    if (this.beingLed && stripclub.stepBeingLed(this, dt)) return; // auto-walked alongside the stripper to the back
    if (this.actLock) { stripclub.stepActLock(this, dt); return; } // male "inside" act holds the patron
    if (this.kartSim) { karting.stepKartRide(this, dt); return; }
    if (this.sitting) { this.stepSeated(dt); return; }
    if (this.activity) { bathrooms.stepActivity(this, dt); return; }
    if (this.toss) { bathrooms.stepToss(this, dt); return; }
    // In the rooftop pool footprint → swim (slower, floats + paddles below).
    const inPool = inRooftopPool(this.pos.x, this.pos.z, this.currentFloor);
    let mx = this.joy.x;
    let mz = -this.joy.y;
    if (this.keys.has("w") || this.keys.has("arrowup")) mz += 1;
    if (this.keys.has("s") || this.keys.has("arrowdown")) mz -= 1;
    if (this.keys.has("d") || this.keys.has("arrowright")) mx += 1;
    if (this.keys.has("a") || this.keys.has("arrowleft")) mx -= 1;

    // Build the world-space target velocity from input. Zero when there's no
    // input (or we're at a station) so the velocity eases back down to a stop.
    let tvx = 0, tvz = 0;
    const len = Math.hypot(mx, mz);
    const hasInput = len > 0.08 && !this.playingStation;
    if (hasInput) {
      mx /= len; mz /= len;
      const sin = Math.sin(this.yaw), cos = Math.cos(this.yaw);
      const dx = mz * sin - mx * cos;
      const dz = mz * cos + mx * sin;
      const speed = WALK_SPEED * (this.keys.has("shift") ? SPRINT_MULT : 1) * (inPool ? 0.45 : 1);
      tvx = dx * speed; tvz = dz * speed;
    }

    // Light momentum: ease the live velocity toward the target — accelerating
    // while there's input, decelerating to a glide-stop when it releases.
    const tau = hasInput ? ACCEL_TAU : DECEL_TAU;
    const k = 1 - Math.exp(-dt / tau);
    this.vel.x += (tvx - this.vel.x) * k;
    this.vel.z += (tvz - this.vel.z) * k;

    const speedNow = Math.hypot(this.vel.x, this.vel.z);
    this.moving = speedNow > MOVE_EPS && !this.playingStation;
    // Fraction of the intended move actually achieved after collision. Velocity is
    // input-shaped, so pressing into a wall keeps it high even though you're pinned
    // — which used to keep the stride/bob/footsteps running at full tick and made
    // the camera "jog in place" whenever you brushed a wall or doorframe. Gate
    // `moving` and the stride rate on real displacement instead.
    let moveFrac = 1;
    if (speedNow > 1e-4) {
      // Collide-and-slide: advance along the velocity, sub-stepped so a long
      // frame can't tunnel a thin wall; resolvePoint slides us along anything hit.
      let mvx = this.vel.x * dt, mvz = this.vel.z * dt;
      const travel = Math.hypot(mvx, mvz);
      const steps = travel > MAX_STEP ? Math.ceil(travel / MAX_STEP) : 1;
      const sx = mvx / steps, sz = mvz / steps;
      const px = this.pos.x, pz = this.pos.z;
      for (let i = 0; i < steps; i++) {
        this.pos.x += sx; this.pos.z += sz;
        this.resolvePoint(this.pos, this.feetY, true);
      }
      if (travel > 1e-6) moveFrac = Math.min(1, Math.hypot(this.pos.x - px, this.pos.z - pz) / travel);
      if (moveFrac < 0.12) this.moving = false; // pinned head-on → stand, don't jog in place
      if (this.moving) {
        // Swing the body to face where we're heading, so A/D strafe and S
        // backpedal visibly turn the avatar (W+A => up-left, etc.).
        const turn = 1 - Math.pow(TURN_RESPONSE, dt);
        this.bodyYaw = lerpAngle(this.bodyYaw, Math.atan2(this.vel.x, this.vel.z), turn);
        // Gently swing the camera to sit behind the walking direction too, so you
        // end up looking where you're going — unless you're dragging to look.
        if (this.dragId === null) {
          const camFollow = 1 - Math.pow(CAM_FOLLOW_RESPONSE, dt);
          this.yaw = lerpAngle(this.yaw, this.bodyYaw, camFollow);
        }
      }
    }

    // Resolve height (floor / stairs / elevator) AFTER the x/z move so the
    // horizontal feel is unchanged — y is a pure overlay on top of it.
    this.updateVertical(dt);

    // Stride rate follows the movement actually achieved, so sliding along a wall
    // at a shallow angle strides slower instead of full-tilt jogging.
    this.phase += dt * (this.moving ? 9 * Math.max(moveFrac, 0.35) : 1.5);
    const bob = this.moving ? Math.abs(Math.sin(this.phase)) * 0.07 : 0;

    // Footsteps: one per foot-plant (each half-stride, where sin(phase) crosses
    // zero) while actually walking on the ground; louder the faster the stride.
    const cycle = Math.floor(this.phase / Math.PI);
    if (this.moving && this.grounded && cycle !== this.lastStepCycle) {
      playFootstep(this.surfaceUnderfoot(), THREE.MathUtils.clamp(speedNow / WALK_SPEED, 0.45, 1.6));
    }
    this.lastStepCycle = cycle;

    // Body lean: tip forward with speed and bank into turns so momentum reads
    // visually. Smoothed, and applied in the avatar's local frame (YXZ order so
    // yaw orients first, then forward-pitch, then roll).
    const dyaw = this.bodyYaw - this.prevBodyYaw;
    const yawRate = Math.atan2(Math.sin(dyaw), Math.cos(dyaw)) / Math.max(dt, 1e-3);
    this.prevBodyYaw = this.bodyYaw;
    const targetPitch = THREE.MathUtils.clamp(speedNow / WALK_SPEED, 0, 1.4) * 0.12;
    const targetRoll = THREE.MathUtils.clamp(-yawRate * 0.05, -0.18, 0.18);
    const leanK = 1 - Math.pow(0.0015, dt);
    this.leanPitch += (targetPitch - this.leanPitch) * leanK;
    this.leanRoll += (targetRoll - this.leanRoll) * leanK;

    this.avatar.position.set(this.pos.x, this.posY + bob, this.pos.z);
    this.avatar.rotation.order = "YXZ";
    this.avatar.rotation.set(this.leanPitch, this.bodyYaw, this.leanRoll);
    animateAvatar(this.avatar, this.phase, this.moving, this.currentDance ?? undefined, this.beatPhase);
    if (inPool) this.applySwim(dt); // float prone + paddle, overriding the walk pose

    // PERF: the proximity/UI prompt checks each loop stations/NPCs/zones (some
    // with wallBetween collider scans). The player moves ~0.1u per frame, so
    // ~10 Hz is indistinguishable for prompt flips — run the group every 6th
    // frame, staggered across two frames to smooth the cost.
    this.uiTick = (this.uiTick + 1) % 6;
    if (this.uiTick === 0) {
      this.updateNearest();
      this.updateExitZone();
      this.updateNearVice();
      this.updateNearAlarm();
      elevators.updateElevatorUI(this);
      this.updateNearSeat();
    } else if (this.uiTick === 3) {
      stripclub.updateNearStripper(this);
      stripclub.updateNearRoamer(this);
      stripclub.updateStripClub(this);
      bathrooms.updateNearBathroom(this);
    }
    this.updateViceGesture(); // every frame — drives an active gesture animation
    // Track room changes and fire callback
    const newRoomId = roomAt(this.pos.x, this.pos.z, this.currentFloor)?.id ?? null;
    if (newRoomId !== this.currentRoomId) {
      this.currentRoomId = newRoomId;
      this.opts.onRoomChange?.(newRoomId);
    }
    this.updateEmote();
  }

  /** Float the player prone on the pool surface with a paddle stroke, overriding
   *  the upright walk pose while inside the water footprint. animateAvatar resets
   *  arm roll + leg pitch each frame, so the pose cleanly reverts on exit. */
  applySwim(dt: number) {
    this.swimPhase += dt * 3.6;
    poseSwim(this.avatar, this.swimPhase, this.pos.x, this.pos.z, this.bodyYaw);
  }

  // Latch whether the player is standing right at a pull station (closer than the
  // station range — you have to walk up to the wall and reach for it).
  static readonly ALARM_PULL_RANGE = 2.4;
  /** Is a wall between the player and (tx,tz)? Stops the ray short of the target so the
   *  target's OWN wall/cabinet collider doesn't self-block. Prevents interaction prompts
   *  from reaching through walls (e.g. the courtyard pull lighting up interior machines). */
  wallBetween(tx: number, tz: number): boolean {
    const dx = tx - this.pos.x, dz = tz - this.pos.z;
    const d = Math.hypot(dx, dz);
    if (d < 1.0) return false; // adjacent — nothing can be between
    const bx = tx - (dx / d) * 0.8, bz = tz - (dz / d) * 0.8; // stop 0.8u short of the target
    for (const c of this.collidersByFloor.get(this.currentFloor) ?? []) {
      if (segHitsBox(this.pos.x, this.pos.z, bx, bz, c.minX, c.minZ, c.maxX, c.maxZ)) return true;
    }
    return false;
  }

  updateNearAlarm() {
    let near = false;
    for (const p of this.alarmPulls) {
      if (p.floor !== this.currentFloor) continue;
      if (p.y != null && Math.abs(this.feetY - p.y) > 3) continue; // elevated strip pull (e.g. Nugget upper floor)
      if (Math.hypot(this.pos.x - p.x, this.pos.z - p.z) < CasinoScene.ALARM_PULL_RANGE && !this.wallBetween(p.x, p.z)) { near = true; break; }
    }
    if (near !== this.nearAlarm) { this.nearAlarm = near; this.opts.onNearAlarm?.(near); }
  }

  updateNearSeat() {
    const near = !this.playingStation && !!this.nearestSeat();
    if (near !== this.nearSeat) { this.nearSeat = near; this.opts.onNearSeat?.(near); }
  }

  /** Swell the club beat as the player nears the stage on their current floor. */
  updateClubAudio() {
    const dist = Math.hypot(this.pos.x - 57, this.pos.z + 21); // stage at (57, -21)
    setClubIntensity(Math.max(0, 1 - dist / 26), this.currentFloor);
  }

  /** Feed the floor soundscape the distance to the nearest slot / wheel / table
   *  on this level (so the right machine sounds swell as you approach) plus an
   *  indoor flag that fades the crowd murmur out on the open rooftop/courtyard. */
  updateSoundscape() {
    let slot = Infinity, wheel = Infinity, table = Infinity;
    for (const s of STATIONS) {
      if ((s.floor ?? 0) !== this.currentFloor) continue;
      const d = Math.hypot(this.pos.x - s.x, this.pos.z - s.z);
      if (s.kind === "slot") { if (d < slot) slot = d; }
      else if (s.kind === "wheel") { if (d < wheel) wheel = d; }
      else if (s.kind === "table") { if (d < table) table = d; }
    }
    const id = this.currentRoomId;
    // Crowd-murmur bed: a faint city-noise wash on the open strip (roomAt → null),
    // off on the open-air decks, and barely audible inside the enclosed casino —
    // there's nothing there to mask it, so it otherwise just reads as background
    // hiss. Strip BUILDINGS aren't global ROOMS (roomAt is null inside them), so
    // without this check the full street wash bled into the dive bar / strip club
    // / Nugget etc.; treat their interiors as enclosed via STRIP_CAM_ROOMS.
    const outdoorDeck = id === "courtyard" || id === "golf" || id === "obsdeck" || (id?.startsWith("roof") ?? false);
    const inStripBuilding = id === null && STRIP_CAM_ROOMS.some(
      (r) => this.pos.x > r.minX && this.pos.x < r.maxX && this.pos.z > r.minZ && this.pos.z < r.maxZ,
    );
    const murmur = outdoorDeck ? 0 : inStripBuilding ? 0.12 : id === null ? 0.1 : 0.12;
    updateCasinoAmbience({ slot, wheel, table }, murmur);

    // Crosswalk APS buttons: locator tone + walk chirp from the nearest button.
    let nearD = Infinity, nearWalk = false;
    for (const p of this.pedSignals) {
      const d = Math.hypot(this.pos.x - p.x, this.pos.z - p.z);
      if (d < nearD) { nearD = d; nearWalk = p.walking; }
    }
    updateCrosswalkAudio(nearD, nearWalk);
  }



  // ── Interactive bathroom fixtures ─────────────────────────────────────────
  static readonly BATH_RANGE = 1.4;












  // ── Paper-towel toss (Office-Jerk minigame) ───────────────────────────────
  static readonly TOSS_AIM_SENS = 0.0042; // rad of aim per px of mouse
  static readonly TOSS_AIM_CLAMP = 0.8;   // max lateral aim either way







  /** Which building's alarm zone (x,z) is in — "casino" for anything not in a strip
   *  building. Used to scope a pull + flash to one building. */
  alarmZoneAt(x: number, z: number): string {
    for (const zn of ALARM_ZONES) if (x >= zn.minX && x <= zn.maxX && z >= zn.minZ && z <= zn.maxZ) return zn.id;
    return "casino";
  }

  /** Start the alarm for the building the player is standing in: only THAT zone's
   *  strobes flash, for 20s. Called by the shell once the server confirmed the fine.
   *  Records the zone as locally-ORIGINATED so getLocalPose broadcasts it to other
   *  players (who mirror the effect). */
  triggerAlarm(seconds = 20): string {
    const zone = this.alarmZoneAt(this.pos.x, this.pos.z);
    this.triggerAlarmZone(zone, seconds);
    this.originAlarmZone = zone;
    this.originAlarmUntil = this.clock.getElapsedTime() + seconds;
    return zone; // "casino" → voice evac; strip buildings → horn
  }

  /** Light a zone's strobes/horn for `seconds`, without marking it as ours to
   *  broadcast. Shared by the local pull and the remote-mirror path. */
  triggerAlarmZone(zone: string, seconds = 20): void {
    this.alarmZones.set(zone, this.clock.getElapsedTime() + seconds);
  }

  /** Mirror a remote player's pulled alarm: run the zone's strobes (here) + signal
   *  React to run the audio/flash FX. Guarded so the 12 Hz snapshot stream only
   *  fires the FX once per pull. Observed alarms are NOT re-broadcast (only the
   *  originator's pose carries `alarm`), so there's no relay echo. */
  observeRemoteAlarm(zone: string): void {
    if (this.clock.getElapsedTime() < (this.alarmZones.get(zone) ?? 0)) return; // already lit
    this.triggerAlarmZone(zone);
    this.opts.onRemoteAlarm?.(zone);
  }

  /** Flash each strobe lens (per its building's alarm zone) like a real notification
   *  appliance — one BRIEF white pop per second (~80 ms), not a half-duty blink —
   *  and restore idle glow once all are clear. With "Reduce strobing" (graphics
   *  settings) the pop becomes a slow 0.5 Hz on/off glow and the light cones stay
   *  off entirely (photosensitivity accommodation). */
  updateAlarm() {
    const t = this.clock.getElapsedTime();
    let anyActive = false;
    for (const u of this.alarmZones.values()) if (t < u) { anyActive = true; break; }
    if (!anyActive && !this.alarmWasActive) return; // nothing to do when idle
    const reduce = !!this.quality.reduceStrobing;
    const on = reduce ? Math.floor(t) % 2 === 0 : t % 1 < 0.08; // gentle 0.5 Hz blink vs 1 Hz strobe pop
    for (const lens of this.alarmLenses) {
      // The lens overlay is a bright burst; it's simply shown on the flash and hidden
      // otherwise (so there's no white dot when idle — the device texture's lens shows).
      const active = t < (this.alarmZones.get((lens.userData.alarmZone as string) ?? "casino") ?? 0);
      lens.visible = active && on && !(reduce && lens.userData.strobeCone);
    }
    // Bound the alarm AUDIO to the player's proximity to the alarming building, so it's
    // only audible near that building's appliances (not across the whole map).
    let gain = 0;
    for (const [zid, until] of this.alarmZones) {
      if (t >= until) continue;
      const zn = ALARM_ZONES.find((z) => z.id === zid);
      const d = zn ? distToBox(this.pos.x, this.pos.z, zn.minX, zn.minZ, zn.maxX, zn.maxZ)
                   : distToBox(this.pos.x, this.pos.z, -46, -60, 64, 58); // "casino" = the casino building + courtyard
      gain = Math.max(gain, 1 - d / 18); // full inside, fades out by ~18u
    }
    setZoneAlarmGain(gain);
    const audible = gain > 0.02; // within audio range of the alarming building
    if (audible !== this.alarmAudible) { this.alarmAudible = audible; this.opts.onAlarmAudible?.(audible); }
    this.alarmWasActive = anyActive;
  }

  updateNearVice() {
    let kind: "bar" | "dealer" | null = null;
    let best = VICE_RANGE;
    for (const b of BAR_ZONES) {
      if (b.floor !== this.currentFloor) continue;
      const d = Math.hypot(this.pos.x - b.x, this.pos.z - b.z);
      if (d < best) { best = d; kind = "bar"; }
    }
    if (this.dealerNpc && this.dealerNpc.room.floor === this.currentFloor) {
      const d = Math.hypot(this.pos.x - this.dealerNpc.pos.x, this.pos.z - this.dealerNpc.pos.z);
      if (d < best) { best = d; kind = "dealer"; }
    }
    // Roaming cocktail waitresses are a mobile bar — buy a drink off the tray.
    for (const n of this.npcs) {
      if (n.kind !== "waitress" || n.floor !== this.currentFloor) continue;
      const d = Math.hypot(this.pos.x - n.pos.x, this.pos.z - n.pos.z);
      if (d < best) { best = d; kind = "bar"; }
    }
    if (kind !== this.nearViceKind) { this.nearViceKind = kind; this.opts.onNearVice?.(kind); }

    const nearC = this.currentFloor === CASHIER_POS.floor
      && Math.hypot(this.pos.x - CASHIER_POS.x, this.pos.z - CASHIER_POS.z) < 3.6;
    if (nearC !== this.nearCashier) { this.nearCashier = nearC; this.opts.onNearCashier?.(nearC); }
  }

  /** Trigger a drink/smoke gesture (called by the shell after a purchase). It's
   *  broadcast via getLocalPose so other players see it too. */
  playVice(kind: "drink" | "drug") {
    const dur = kind === "drink" ? 2.6 : 3.0;
    this.viceGesture = { type: kind, until: this.clock.getElapsedTime() + dur };
    const parts = this.avatar.userData.parts as { rightArm: THREE.Object3D } | undefined;
    if (!parts || this.viceProp) return;
    this.viceProp = makeViceProp(kind);
    parts.rightArm.add(this.viceProp);
  }

  /** Play a ~6-second emote on the local avatar (broadcast via getLocalPose). */
  playEmote(id: string) { this.emote = { id, until: this.clock.getElapsedTime() + EMOTE_DUR }; }

  updateEmote() {
    if (!this.emote) return;
    const t = this.clock.getElapsedTime();
    if (t >= this.emote.until) { this.emote = null; return; }
    const parts = this.avatar.userData.parts as PoseParts | undefined;
    if (parts) applyEmotePose(parts, this.emote.id, t);
  }

  updateViceGesture() {
    if (!this.viceGesture) return;
    const t = this.clock.getElapsedTime();
    const parts = this.avatar.userData.parts as { rightArm: THREE.Object3D; head: THREE.Object3D } | undefined;
    if (t >= this.viceGesture.until || !parts) {
      if (this.viceProp) { parts?.rightArm.remove(this.viceProp); disposeGroup(this.viceProp); this.viceProp = undefined; }
      if (this.vicePuff) { this.scene.remove(this.vicePuff); disposeGroup(this.vicePuff); this.vicePuff = undefined; }
      this.viceGesture = null;
      return;
    }
    // Raise the right arm so the hand meets the mouth.
    parts.rightArm.rotation.x = -2.3;
    parts.rightArm.rotation.z = -0.55;
    if (this.viceGesture.type === "drink") {
      parts.head.rotation.x = -0.28 + Math.sin(t * 6) * 0.12; // tip-back sips
    } else {
      // Smoke: a soft puff rising + fading from the mouth.
      if (!this.vicePuff) {
        this.vicePuff = new THREE.Mesh(
          new THREE.SphereGeometry(0.12, 8, 8),
          new THREE.MeshBasicMaterial({ color: 0xbfc4cc, transparent: true, opacity: 0.5 }),
        );
        this.scene.add(this.vicePuff);
      }
      const cycle = (t * 0.6) % 1; // 0→1 rise/fade loop
      const m = this.vicePuff.material as THREE.MeshBasicMaterial;
      m.opacity = 0.45 * (1 - cycle);
      this.vicePuff.scale.setScalar(0.6 + cycle * 1.4);
      this.vicePuff.position.set(this.pos.x + Math.sin(this.bodyYaw) * 0.35,
        this.posY + 1.75 + cycle * 0.7, this.pos.z + Math.cos(this.bodyYaw) * 0.35);
    }
  }

  /** Sample the walking-surface height, update floor, and run jump/gravity. */
  updateVertical(dt: number) {
    // 1. Base surface height from the floor / stairs / elevator.
    let surfaceY: number;
    const stair = stairAt(this.pos.x, this.pos.z, this.feetY, this.currentFloor);
    this.onStair = !!stair;
    if (stair) {
      surfaceY = stair.y;
      // Hysteresis at the ends so standing on the threshold doesn't flicker;
      // commit to the flight's low/high floor (works for any stacked flight).
      if (stair.t > 0.92) this.currentFloor = stair.highFloor;
      else if (stair.t < 0.08) this.currentFloor = stair.lowFloor;
      this.ridingElevator = -1;
    } else {
      const idx = this.elevators.findIndex((e) => elevatorAt(this.pos.x, this.pos.z) === e.b.spec);
      if (idx >= 0) {
        // Standing in the cab → ride it. The cab only moves under command
        // (updateElevatorSystem), so the player can only be here when it's
        // present; while it's settled at a floor, you're on that floor.
        const el = this.elevators[idx];
        this.ridingElevator = idx;
        surfaceY = el.y;
        if (el.phase !== "moving") this.currentFloor = el.atFloor;
      } else {
        this.ridingElevator = -1;
        surfaceY = floorBaseY(this.currentFloor);
      }
    }

    // 2. Standing on top of a half-wall: if we're horizontally over a low
    //    collider and our feet are near/above its top, that becomes the ground.
    let groundY = surfaceY;
    for (const b of this.boxColliders) {
      if (b.floor !== this.currentFloor || b.top <= surfaceY + 0.05 || !isFinite(b.top)) continue;
      if (this.pos.x > b.minX && this.pos.x < b.maxX && this.pos.z > b.minZ && this.pos.z < b.maxZ
        && this.feetY >= b.top - 0.5) {
        groundY = Math.max(groundY, b.top);
      }
    }
    // Walkable platforms / ramps (e.g. a mezzanine + its staircase). Engage only
    // when the feet are at/near the surface, so you walk UNDER a mezzanine on the
    // ground floor but climb its ramp when you step onto the bottom of it.
    for (const pf of this.platforms) {
      if (this.pos.x < pf.minX || this.pos.x > pf.maxX || this.pos.z < pf.minZ || this.pos.z > pf.maxZ) continue;
      const py = pf.axis === "flat" ? pf.yLo
        : pf.yLo + (pf.yHi - pf.yLo) * (pf.axis === "z" ? (this.pos.z - pf.minZ) / (pf.maxZ - pf.minZ) : (this.pos.x - pf.minX) / (pf.maxX - pf.minX));
      if (this.feetY >= py - 0.7) groundY = Math.max(groundY, py);
    }

    // 3. Jump + gravity. Grounded: stick to the ground (smoothly follows
    //    stairs/elevator) but start falling if we walk off a ledge.
    if (this.keys.has(" ") && this.grounded) { this.vy = JUMP_VELOCITY; this.grounded = false; }
    if (this.grounded) {
      if (groundY < this.feetY - 0.1) this.grounded = false; // stepped off an edge
      else { this.feetY = groundY; this.vy = 0; }
    }
    if (!this.grounded) {
      this.vy -= GRAVITY * dt;
      this.feetY += this.vy * dt;
      if (this.feetY <= groundY) { this.feetY = groundY; this.vy = 0; this.grounded = true; }
    }
    this.posY = this.feetY;
  }





  /** Clamp inside the walls and push out of station footprints + decor boxes.
   *  `feetY` is the mover's foot height: a collider whose top is at/below the
   *  feet doesn't block (you've jumped above it and can stand on top). */
  resolvePoint(p: THREE.Vector3, feetY: number, applyElevator = false, floor = this.currentFloor) {
    // A few settle passes: pushing out of one collider can land you inside a
    // neighbour (corners where a wall meets a table), so re-resolve until stable.
    // Each pass uses circle-vs-surface closest-point pushes, which slide along
    // faces and round corners instead of snapping you to an edge plane.
    for (let iter = 0; iter < RESOLVE_ITERS; iter++) {
      // Perimeter walls: clamp inside the world box. (Clamping from the inside
      // has no corner ambiguity, so it stays smooth.)
      p.x = THREE.MathUtils.clamp(p.x, WORLD.minX + WORLD_PAD, WORLD.maxX - WORLD_PAD);
      p.z = THREE.MathUtils.clamp(p.z, WORLD.minZ + WORLD_PAD, WORLD.maxZ - WORLD_PAD);

      // Tables / stations: circle-vs-circle radial push (per-floor bucket).
      for (const s of STATIONS_BY_FLOOR.get(floor) ?? []) {
        if (s.y != null && Math.abs(feetY - s.y) > 3) continue; // elevated strip floor: don't project onto the level below/above
        const r = stationCollideRadius(s);
        if (r <= 0) continue;
        const minDist = r + PLAYER_RADIUS;
        const dx = p.x - s.x, dz = p.z - s.z;
        const d = Math.hypot(dx, dz);
        if (d > 0.0001 && d < minDist) {
          p.x = s.x + (dx / d) * minDist;
          p.z = s.z + (dz / d) * minDist;
        }
      }

      // Walls / half-walls / decor boxes on this floor (per-floor bucket).
      for (const b of this.collidersByFloor.get(floor) ?? []) {
        if (feetY >= b.top - 0.05) continue;    // jumped above it → pass / land on top
        if (feetY + 1.7 <= (b.bottom ?? -Infinity)) continue;  // below it (e.g. ground floor under a mezzanine railing)
        pushOutAABB(p, b.minX, b.maxX, b.minZ, b.maxZ);
      }

      if (applyElevator) this.resolveElevators(p);
    }
  }

  /** Elevator collision (local player only): keep a rider inside the cab, and
   *  block everyone else from walking into the shaft unless the cab is parked
   *  here with its doors open. */
  resolveElevators(p: THREE.Vector3) {
    for (let i = 0; i < this.elevators.length; i++) {
      const el = this.elevators[i];
      const s = el.b.spec;
      const cabHere = el.atFloor === this.currentFloor && el.door > 0.6 && el.phase !== "moving";
      if (this.ridingElevator === i) {
        // Stay inside the cab; step out the south doorway only when it's open.
        p.x = THREE.MathUtils.clamp(p.x, s.minX + PLAYER_RADIUS, s.maxX - PLAYER_RADIUS);
        if (cabHere) p.z = Math.min(p.z, s.maxZ - PLAYER_RADIUS);
        else p.z = THREE.MathUtils.clamp(p.z, s.minZ + PLAYER_RADIUS, s.maxZ - PLAYER_RADIUS);
        continue;
      }
      if (cabHere) continue; // open & present → walk straight in
      pushOutAABB(p, s.minX, s.maxX, s.minZ, s.maxZ);
    }
  }

  updateNearest() {
    let best: Station | null = null;
    let bestD = STATION_INTERACT_RANGE;
    for (const s of STATIONS) {
      if ((s.floor ?? 0) !== this.currentFloor) continue; // ignore other floors' stations
      if (s.y != null && Math.abs(this.feetY - s.y) > 3) continue; // elevated strip floor: gate by height
      const d = Math.hypot(this.pos.x - s.x, this.pos.z - s.z);
      if (d < bestD && !this.wallBetween(s.x, s.z)) { bestD = d; best = s; }
    }
    const id = best?.id ?? null;
    if (id !== this.nearId) { this.nearId = id; this.opts.onNear(best); }
    // Kart mount prompt (Apex, ground floor, not already riding) — either
    // standing by a parked kart in the pit lane, or at the reception desk.
    let nk = -1;
    let desk = false;
    if (this.currentFloor === 0 && !this.kartSim && kartWorld) {
      for (let i = 0; i < KART_PITS.length; i++) {
        const p = KART_PITS[i];
        if (Math.hypot(this.pos.x - p.x, this.pos.z - p.z) < 2.3) { nk = i; break; }
      }
      if (nk < 0) {
        desk = Math.hypot(this.pos.x - KART_DESK.x, this.pos.z - KART_DESK.z) < KART_DESK.range;
      }
    }
    if (nk !== this.nearKartIdx || desk !== this.nearKartDesk) {
      this.nearKartIdx = nk;
      this.nearKartDesk = desk;
      this.opts.onNearKart?.(nk >= 0 || desk, desk);
    }
  }

  stepRemotes(dt: number) {
    // Expire your own chat balloon (remote balloons expire in the loop below).
    if (this.localChatSprite && this.clock.getElapsedTime() > this.localChatUntil) {
      this.avatar.remove(this.localChatSprite); disposeGroup(this.localChatSprite); this.localChatSprite = undefined;
    }
    const a = 1 - Math.pow(0.0018, dt);
    for (const rec of this.remotes.values()) {
      rec.group.position.x += (rec.target.x - rec.group.position.x) * a;
      rec.group.position.z += (rec.target.z - rec.group.position.z) * a;
      rec.baseY += (rec.targetY - rec.baseY) * a;
      rec.group.rotation.y = lerpAngle(rec.group.rotation.y, rec.targetRy, a);
      // A remote in a kart is SEATED, not walking. Their pose still reports
      // anim:"walk" (the sim sets sc.moving from kart speed), so taking it at
      // face value is what made drivers look like they were sprinting the
      // circuit on foot. No walk cycle, no head bob, and lift them onto the seat.
      const riding = !!rec.kartMesh;
      // Same story in the rooftop pool: their pose reports walk/idle, so taken at
      // face value they stand bolt upright in the water while their own client
      // shows them swimming. Judged from the interpolated position they're
      // actually drawn at, not the raw target, so the pose flips exactly when the
      // avatar you can see crosses the water's edge.
      const swimming = !riding && inRooftopPool(rec.group.position.x, rec.group.position.z, rec.floor);
      const walking = !riding && !swimming && rec.anim === "walk";
      rec.phase += dt * (walking ? 9 : swimming ? 3.6 : 1.5);
      const bob = walking ? Math.abs(Math.sin(rec.phase)) * 0.07 : 0;
      rec.group.position.y = rec.baseY + bob + (riding ? KART_SEAT_LIFT : 0);
      // Only show players on your floor, plus anyone mid-transition on the stairs
      // or elevator (so you see people coming and going between levels).
      const inTransit = Math.abs(rec.baseY - floorBaseY(rec.floor)) > 0.5;
      rec.group.visible = rec.floor === this.currentFloor || inTransit;
      // Synced strip-club partner (paired stripper) + expiring comment bubbles run
      // regardless of the visibility skip below so they stay placed/cleared correctly.
      if (rec.partner) this.stepPartner(rec, dt);
      if (rec.commentSprite && this.clock.getElapsedTime() > (rec.commentUntil ?? 0)) {
        rec.group.remove(rec.commentSprite); disposeGroup(rec.commentSprite); rec.commentSprite = undefined;
      }
      // Off-floor players aren't drawn — skip the limb posing + gesture work for
      // them (the cheap position/height lerp above still runs, so they're in place
      // and their stair/elevator transit still becomes visible). No visual change.
      if (!rec.group.visible) continue;
      animateAvatar(rec.group, rec.phase, walking, rec.dance ?? undefined, this.beatPhase);
      // Float a swimming remote prone, overriding the upright pose animateAvatar
      // just applied. On exit the root pitch has to be cleared explicitly:
      // animateAvatar resets the LIMBS every frame but never touches the group's
      // own rotation, so without this they'd walk out of the pool still lying
      // face-down in the air.
      if (swimming) {
        poseSwim(rec.group, rec.phase, rec.group.position.x, rec.group.position.z, rec.group.rotation.y);
      } else if (rec.group.rotation.x !== 0) {
        rec.group.rotation.x = 0;
        rec.group.rotation.z = 0;
      }
      // Fold a riding remote into the driving position — the same L-sit + hands
      // on the wheel stepKartRide gives the local driver, so a kart looks driven
      // rather than pushed along by a standing passenger.
      if (riding) {
        const kp = rec.group.userData.parts as (SeatedParts & { leftArm?: THREE.Object3D; rightArm?: THREE.Object3D }) | undefined;
        if (kp) {
          kp.leftLeg.rotation.x = -1.45; kp.rightLeg.rotation.x = -1.45;
          kp.leftKnee.rotation.x = 1.5; kp.rightKnee.rotation.x = 1.5;
          if (kp.leftArm) kp.leftArm.rotation.x = -0.85;
          if (kp.rightArm) kp.rightArm.rotation.x = -0.85;
        }
      }
      // Drink/smoke gesture overrides the right arm (raise hand to mouth).
      const parts = rec.group.userData.parts as { rightArm: THREE.Object3D } | undefined;
      if (parts?.rightArm) {
        if (rec.viceUntil > this.clock.getElapsedTime()) {
          parts.rightArm.rotation.x = -2.3; parts.rightArm.rotation.z = -0.55;
        } else if (rec.viceProp) {
          parts.rightArm.remove(rec.viceProp); disposeGroup(rec.viceProp); rec.viceProp = undefined;
        }
      }
      // Mirror a remote's emote pose (applied after animateAvatar so it wins).
      if (rec.emoteId) {
        if (rec.emoteUntil > this.clock.getElapsedTime()) {
          const ep = rec.group.userData.parts as PoseParts | undefined;
          // Skipped while riding — an emote's arm/leg pose would undo the L-sit
          // and leave them waving from a kart with their legs through the floor.
          if (ep && !riding) applyEmotePose(ep, rec.emoteId, this.clock.getElapsedTime());
        } else {
          rec.emoteId = undefined;
        }
      }
      // Mirror the remote's live hardness — same drive as the local stepPatron: a nude
      // body jiggles + hardens its anatomy from arousal; a clothed male tents the bulge.
      if (rec.jiggle) {
        stripclub.stepJiggle(rec.jiggle, rec.phase, this.clock.getElapsedTime(), dt, rec.arousal);
      } else if (rec.clothedBulge) {
        const bs = rec.clothedBulge.userData.baseScale as THREE.Vector3 | undefined;
        if (bs) { const a = rec.arousal; rec.clothedBulge.scale.set(bs.x * (1 + a * 0.45), bs.y * (1 + a * 0.55), bs.z * (1 + a * 1.1)); rec.clothedBulge.position.z = 0.13 + a * 0.04; }
      }
    }
  }


  /** Place + pose a remote performer's synced partner stripper from their broadcast act.
   *  Reuses the strippers.ts pose helpers so the act reads the same on every screen. */
  stepPartner(rec: RemoteRec, dt: number) {
    const pr = rec.partner, act = rec.act;
    if (!pr) return;
    if (!act || !act.kind || !rec.group.visible) { pr.group.visible = false; return; }
    pr.group.visible = true;
    pr.phase += dt * 1.6; // local grind/thrust clock (act.phase keeps clients loosely aligned)
    const ry = rec.group.rotation.y;
    const fx = Math.sin(ry), fz = Math.cos(ry), beat = pr.phase;
    const bob = Math.sin(pr.phase * 7);
    let d = 0.85, lift = 0, faceRy = ry + Math.PI;
    let pose: "lap" | "kneel" | "bent" | "free" = "lap";
    switch (act.kind) {
      case "lap": d = 0.85; pose = "lap"; break;
      case "nude": d = 1.0; pose = "free"; break;
      case "bj": case "spill": d = 0.7; pose = "kneel"; break;
      case "male_sex": d = 0.6; faceRy = ry; pose = "bent"; break;
      case "hookup":
        if (act.pos === "doggy" || act.pos === "behind") { d = 0.6; faceRy = ry; pose = "bent"; }
        else { d = 0.15; lift = 0.55 + Math.max(0, bob) * 0.12; pose = "lap"; } // ride/reverse/seated → on the lap
        break;
    }
    pr.group.position.set(rec.group.position.x + fx * d, rec.baseY + lift, rec.group.position.z + fz * d);
    pr.group.rotation.y = faceRy;
    switch (pose) {
      case "lap": poseLapDance(pr.group, beat, 0); break;
      case "kneel": poseKneel(pr.group, beat); break;
      case "bent": poseBentOver(pr.group, beat); break;
      case "free": poseFreestyle(pr.group, beat, this.beatPhase, 1, "hips"); break;
    }
    if (pr.jiggle) for (const m of pr.jiggle) m.position.y = (m.userData.by ?? 0) + Math.sin(beat * 7 + (m.userData.ph ?? 0)) * 0.05;
  }




















  resize() {
    const w = this.container.clientWidth, h = this.container.clientHeight;
    if (!w || !h) return;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
    this.composer.setSize(w, h);
    this.attachSceneDepth(w * this.renderScale, h * this.renderScale);
  }

  dispose() {
    this.disposed = true;
    this.renderer.setAnimationLoop(null);
    this.ro?.disconnect();
    for (const id of this.pendingTimers) window.clearTimeout(id);
    this.pendingTimers.clear();
    this.pbrIdleOff?.();
    this.pbrIdleOff = null;
    window.removeEventListener("keydown", this.onKeyDown);
    window.removeEventListener("keyup", this.onKeyUp);
    window.removeEventListener("mousemove", this.onMouseMove);
    // Pointer/wheel handlers live on the canvas — remove them too, else the bound
    // methods keep this whole scene (and its GPU resources) reachable after unmount.
    const el = this.renderer.domElement;
    el.removeEventListener("pointerdown", this.onPointerDown);
    el.removeEventListener("pointermove", this.onPointerMove);
    el.removeEventListener("pointerup", this.onPointerUp);
    el.removeEventListener("pointercancel", this.onPointerUp);
    el.removeEventListener("wheel", this.onWheel);
    if (this.isPointerLocked()) document.exitPointerLock();
    machines.clearRoulette(this);
    machines.clearTableAnims(this);
    machines.clearMinesBoard(this);
    stopClubAudio();
    stopFootstepAudio();
    stopKartAudio();
    this.kartFx?.dispose();
    this.kartFx = null;
    stopCasinoAmbience();
    stopCrosswalkAudio();
    disposeGroup(this.scene);
    disposeGroup(this.labelScene);
    this.petals = null; // its GPU resources went with disposeGroup above
    this.remotes.clear();
    this.roamers.clear();
    this.npcs.length = 0;
    // EffectComposer.dispose() only frees its OWN two buffers + copyPass — it never
    // touches the passes we added, and those own real render targets (GTAO's set,
    // bloom's mip chain, SMAA's edges/weights + area/search textures). The
    // forceContextLoss() below does reclaim the GPU side regardless, but that's a
    // blunt backstop; free them explicitly so the ownership is honest and this
    // still holds if the context teardown ever changes.
    for (const p of this.composer.passes) {
      (p as { dispose?: () => void }).dispose?.();
    }
    // Both PMREM environments are real GPU textures owned by this scene.
    this.envInterior?.dispose();
    this.envNight?.dispose();
    this.envInterior = this.envNight = this.envTex = null;
    this.scene.environment = null;
    this.sceneDepth?.dispose();
    this.composer.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss(); // free the WebGL context + its FBOs/textures
    this.renderer.domElement.remove();
  }

  // ── machines (see systems/machines.ts) ──
  dealCards(x: number, z: number, floor: number, cards: { card: { rank: string; suit: string } | null; dz: number; dx?: number; label?: string; scale?: number }[]) { return machines.dealCards(this, x, z, floor, cards); }
  clearTableCards() { return machines.clearTableCards(this); }
  showCrapsBets(x: number, z: number, floor: number, bets: { label: string; color: number; amount: number }[]) { return machines.showCrapsBets(this, x, z, floor, bets); }
  spinRoulette(x: number, z: number, floor: number, num: number) { return machines.spinRoulette(this, x, z, floor, num); }
  rollDice(x: number, z: number, floor: number, d1: number, d2: number) { return machines.rollDice(this, x, z, floor, d1, d2); }
  flipCoin(x: number, z: number, floor: number, side: "heads" | "tails") { return machines.flipCoin(this, x, z, floor, side); }
  spinSlotReels(x: number, z: number, floor: number, ry: number, sid: string, reels: string[]) { return machines.spinSlotReels(this, x, z, floor, ry, sid, reels); }
  dropPlinkoBall(x: number, z: number, floor: number, ry: number, path: string[], slot: number, multipliers: number[]) { return machines.dropPlinkoBall(this, x, z, floor, ry, path, slot, multipliers); }
  buildMinesBoard(x: number, z: number, floor: number) { return machines.buildMinesBoard(this, x, z, floor); }
  setMinesTile(idx: number, state: "safe" | "mine") { return machines.setMinesTile(this, idx, state); }
  setMinesCursor(idx: number) { return machines.setMinesCursor(this, idx); }


  // ── bathrooms (see systems/bathrooms.ts) ──
  useStall(): boolean { return bathrooms.useStall(this); }
  washHands(): boolean { return bathrooms.washHands(this); }
  useDryer(): boolean { return bathrooms.useDryer(this); }
  grabTowel(): boolean { return bathrooms.grabTowel(this); }


  // ── elevators (see systems/elevators.ts) ──
  elevatorCall() { return elevators.elevatorCall(this); }
  elevatorSelect(floor: number) { return elevators.elevatorSelect(this, floor); }
  stepStripDoors(dt: number) { return elevators.stepStripDoors(this, dt); }


  // ── fx (see systems/fx.ts) ──
  setDance(danceId: string | null) { return fx.setDance(this, danceId); }
  setNightclubBpm(bpm: number) { return fx.setNightclubBpm(this, bpm); }


  // ── karting (see systems/karting.ts) ──
  mountKart(): boolean { return karting.mountKart(this); }
  dismountKart() { return karting.dismountKart(this); }
  applyRace(race: { state: string; entrants: { pid: string; slot: number }[] } | null | undefined) { return karting.applyRace(this, race); }


  // ── camera (see systems/camera.ts) ──
  focusTable(x: number, z: number, floor: number, zoom = 1, ry = 0) { return camera.focusTable(this, x, z, floor, zoom, ry); }
  focusSlot(x: number, z: number, floor: number, ry: number, zoom = 0.5) { return camera.focusSlot(this, x, z, floor, ry, zoom); }
  clearTableFocus() { return camera.clearTableFocus(this); }


  // ── stripclub (see systems/stripclub.ts) ──
  onStripEngageResult(sid: string, ok: boolean) { return stripclub.onStripEngageResult(this, sid, ok); }
  engageRoamer(): boolean { return stripclub.engageRoamer(this); }
  playStripFx(room: number, _kind: string) { return stripclub.playStripFx(this, room, _kind); }
  answerStripperOffer(accept: boolean) { return stripclub.answerStripperOffer(this, accept); }
  chooseSpill(target: "no" | "face" | "inside") { return stripclub.chooseSpill(this, target); }
  choosePrivateAct(act: "no" | "nude" | "hookup") { return stripclub.choosePrivateAct(this, act); }
  setActPosition(id: "ride" | "reverse" | "doggy" | "seated" | "behind" | "knees") { return stripclub.setActPosition(this, id); }
  finishAct() { return stripclub.finishAct(this); }
  requestStripperDance() { return stripclub.requestStripperDance(this); }
  setLocalNude(nude: boolean) { return stripclub.setLocalNude(this, nude); }
  isLocalNude(): boolean { return stripclub.isLocalNude(this); }

}


// Dev: this module is a live-instance engine — a hot patch can't swap code
// inside the already-running scene, which leaves MIXED module versions
// (stale loops/sockets/ghost cars). Force a clean full reload instead.
if (import.meta.hot) import.meta.hot.accept(() => { window.location.reload(); });
