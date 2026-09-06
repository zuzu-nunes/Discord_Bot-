// Ambient casino patrons: spawning, wandering, stair climbing, separation,
// greetings and idle reactions.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.

// ── Wandering NPC patrons (local ambiance, not networked) ────────────────



import * as stripclub from "./stripclub";
import * as THREE from "three";
import { BOOTH, CHAIR, CasinoScene, NPC_STAIR_BOTTOM_Z, NPC_STAIR_TOP_Z } from "../CasinoScene";
import { SKINS, animateAvatar, buildAvatar, buildAvatarLod } from "../../avatars";
import { ATRIUM_VOID, ELEVATORS as ELEVATOR_SPECS, FLOOR_RISE, ROOMS, RoomSpec, STAIRS as STAIR_SPECS, floorBaseY } from "../../layout";
import { STATIONS } from "../../stations";
import { stairAt } from "../../surfaces";
import { AvatarLook } from "../../types";
import { BAR_ZONES, COUCH, NPC_STAIR_X, NPC_TOP_FLOOR, NPC_ZONE_ROOM, Npc, SEAT_DROP, STRIPPER_IDLE_STYLES, SeatedParts, StripperState, WATCH_LINES, npcStalled, segHitsBox } from "../CasinoScene";
import { IDLE_GESTURES, PoseParts, addHookerExtras, addToplessExtras, applyEmotePose, makeTray } from "../avatarExtras";
import { makeBubbleSprite } from "../overlays";
import { lerpAngle } from "../sceneUtils";

export function spawnNpcs(sc: CasinoScene) {
  // Themed patrons + staff, each assigned to a room so they roam plausibly
  // without trying to path through walls. (roomId, look, speed)
  const specs: { roomId: string; look: Partial<AvatarLook>; speed: number; travels?: boolean; kind?: "hooker" | "waitress"; male?: boolean }[] = [
    // ── Ground floor ──
    { roomId: "hall", look: { skin: 3, hair: 2, shirt: 3, pants: 0, hat: 3 }, speed: 2.3 },
    { roomId: "hall", look: { skin: 6, hair: 7, shirt: 7, pants: 1, hat: 5 }, speed: 2.0 },
    // Cocktail waitress working the floor (bright top, no hat).
    { roomId: "hall", look: { skin: 4, hair: 5, shirt: 1, pants: 4, hat: 0 }, speed: 2.7 },
    { roomId: "bar", look: { skin: 1, hair: 4, shirt: 4, pants: 2, hat: 0 }, speed: 1.8 },
    { roomId: "salon", look: { skin: 2, hair: 1, shirt: 6, pants: 3, hat: 2 }, speed: 1.6 },
    { roomId: "arcade", look: { skin: 5, hair: 3, shirt: 2, pants: 1, hat: 4 }, speed: 2.4 },
    { roomId: "diner", look: { skin: 0, hair: 6, shirt: 5, pants: 0, hat: 1 }, speed: 2.0 },
    // ── Upper floors (room-bound patrons) ──
    { roomId: "mezz2", look: { skin: 1, hair: 2, shirt: 4, pants: 1, hat: 0 }, speed: 2.2 },
    { roomId: "bar2", look: { skin: 4, hair: 5, shirt: 1, pants: 4, hat: 0 }, speed: 2.4 },
    { roomId: "mezz3", look: { skin: 3, hair: 7, shirt: 7, pants: 2, hat: 5 }, speed: 2.1 },
    { roomId: "obsdeck", look: { skin: 6, hair: 3, shirt: 2, pants: 1, hat: 3 }, speed: 2.3 },
    { roomId: "roofdeck", look: { skin: 2, hair: 4, shirt: 6, pants: 3, hat: 2 }, speed: 2.0 },
    { roomId: "roofdeck", look: { skin: 5, hair: 1, shirt: 1, pants: 0, hat: 0 }, speed: 2.5 },
    // ── Nightclub: working girls (approach + greet) + normal patrons ──
    { roomId: "club0", look: { skin: 5, hair: 5, shirt: 1, pants: 4, hat: 0 }, speed: 2.6, kind: "hooker" },
    { roomId: "club0", look: { skin: 2, hair: 4, shirt: 6, pants: 3, hat: 0 }, speed: 2.4 },
    { roomId: "club1", look: { skin: 4, hair: 1, shirt: 5, pants: 1, hat: 0 }, speed: 2.7, kind: "hooker" },
    { roomId: "club1", look: { skin: 6, hair: 7, shirt: 2, pants: 4, hat: 0 }, speed: 2.5 },
    { roomId: "club2", look: { skin: 1, hair: 5, shirt: 1, pants: 0, hat: 0 }, speed: 2.6, kind: "hooker" },
    { roomId: "club2", look: { skin: 3, hair: 2, shirt: 6, pants: 3, hat: 0 }, speed: 2.4 },
    { roomId: "club3", look: { skin: 0, hair: 4, shirt: 5, pants: 1, hat: 0 }, speed: 2.7, kind: "hooker" },
    { roomId: "club3", look: { skin: 5, hair: 1, shirt: 2, pants: 4, hat: 0 }, speed: 2.5 },
    // One male escort (open shirt + a little something) for the ladies.
    { roomId: "club2", look: { skin: 4, hair: 3, shirt: 0, pants: 1, hat: 0 }, speed: 2.6, kind: "hooker", male: true },
    // ── Roaming cocktail waitresses with a beer tray (sell drinks + offer) ──
    { roomId: "hall", look: { skin: 4, hair: 5, shirt: 1, pants: 4, hat: 0 }, speed: 2.5, kind: "waitress" },
    { roomId: "bar", look: { skin: 2, hair: 4, shirt: 1, pants: 2, hat: 0 }, speed: 2.4, kind: "waitress" },
    { roomId: "club0", look: { skin: 5, hair: 1, shirt: 6, pants: 3, hat: 0 }, speed: 2.5, kind: "waitress" },
    // ── Travellers who ride the stairs between floors ──
    { roomId: "atrium", look: { skin: 0, hair: 6, shirt: 5, pants: 0, hat: 1 }, speed: 2.4, travels: true },
    { roomId: "skyfloor", look: { skin: 3, hair: 2, shirt: 3, pants: 0, hat: 3 }, speed: 2.2, travels: true },
    { roomId: "obsdeck", look: { skin: 6, hair: 7, shirt: 7, pants: 1, hat: 5 }, speed: 2.3, travels: true },
  ];
  for (let i = 0; i < specs.length; i++) {
    const sp = specs[i];
    const room = ROOMS.find((r) => r.id === sp.roomId);
    if (!room) continue;
    const group = buildAvatar(sp.look, { shadows: false });
    const pos = randomPointInRoom(sc, room);
    group.position.copy(pos);
    let jiggle: THREE.Object3D[] | undefined;
    if (sp.kind === "hooker") jiggle = addHookerExtras(group, sp.male);
    else if (sp.kind === "waitress") group.add(makeTray());
    sc.scene.add(group);
    sc.npcs.push({
      group, pos, target: randomPointInRoom(sc, room), ry: 0,
      speed: sp.speed, phase: i * 2, repath: 0, room,
      floor: room.floor, y: floorBaseY(room.floor), travels: !!sp.travels, climb: null,
      kind: sp.kind, jiggle,
    });
  }

  // Shady drug dealer — dark hoodie, lurks and roams the main gaming floor.
  const hall = ROOMS.find((r) => r.id === "hall");
  if (hall) {
    const group = buildAvatar({ skin: 2, hair: 0, shirt: 0, pants: 0, hat: 5 }, { shadows: false });
    const pos = randomPointInRoom(sc, hall);
    group.position.copy(pos);
    sc.scene.add(group);
    const dealer: Npc = {
      group, pos, target: randomPointInRoom(sc, hall), ry: 0,
      speed: 1.7, phase: 0, repath: 0, room: hall,
      floor: 0, y: 0, travels: false, climb: null,
    };
    sc.npcs.push(dealer);
    sc.dealerNpc = dealer;
  }

  // ── Strip-building patrons (the dive bar + strip club interiors aren't global
  //    ROOMS, so each NPC gets an inline wander AABB — reuses the full wander /
  //    greet / jiggle system). Collider-avoidance in randomPointInRoom keeps them
  //    off the bar, pool tables, stage, etc. ──
  const stripRoom = (id: string, minX: number, maxX: number, minZ: number, maxZ: number): RoomSpec =>
    ({ id, name: id, floor: 0, minX, maxX, minZ, maxZ });
  const DIVE = stripRoom("dive", -38, -13, -142, -101);
  // Clothed patrons roam the OPEN FRONT FLOOR only (z>-115) — clear of the stage/runway,
  // the back rooms (z<-116) and the bar (x>40) — so they never path into a wall
  // and wedge in a corner. (Was z[-126,-102], which overlapped all of those.)
  const SAPPHIRE = stripRoom("sapphire", 15, 39, -114, -103);
  // Strippers roam the OPEN FRONT FLOOR only — clear of the stage/runway (z<-116),
  // the back rooms (z<-116) and the bar (x>40) — so they never wedge into a
  // wall and stall. They still proposition any player who walks onto the floor.
  const SAPPHIRE_FLOOR = stripRoom("sapphire", 16, 38, -114, -103);
  const NUGGET = stripRoom("nugget", 54, 79, -170, -103); // ground floor only (walkers stay at y=0)
  const stripSpecs: { room: RoomSpec; look: Partial<AvatarLook>; speed: number; kind?: Npc["kind"]; male?: boolean; nude?: boolean; sid?: string }[] = [
    // Dive bar — drinkers milling about.
    { room: DIVE, look: { skin: 1, hair: 4, shirt: 4, pants: 2, hat: 3 }, speed: 1.7 },
    { room: DIVE, look: { skin: 5, hair: 2, shirt: 6, pants: 1, hat: 0 }, speed: 2.0 },
    { room: DIVE, look: { skin: 3, hair: 6, shirt: 2, pants: 4, hat: 1 }, speed: 1.9 },
    // Strip club — the stage/pole dancers live in spawnStripperDancers; keep a few
    // clothed patrons watching, two topless floor strippers that ROAM + proposition
    // nearby players (lap-dance offer flow), and one nude male stripper that roams but
    // only ever performs on a player-initiated request (kind "stripper" + male).
    { room: SAPPHIRE, look: { skin: 3, hair: 2, shirt: 2, pants: 1, hat: 5 }, speed: 2.2 },
    { room: SAPPHIRE, look: { skin: 5, hair: 4, shirt: 3, pants: 0, hat: 0 }, speed: 2.0 },
    { room: SAPPHIRE_FLOOR, look: { skin: 0, hair: 7, pants: 1 }, speed: 2.6, kind: "stripper", sid: "rs0" },
    { room: SAPPHIRE_FLOOR, look: { skin: 5, hair: 4, pants: 1 }, speed: 2.5, kind: "stripper", sid: "rs1" },
    { room: SAPPHIRE_FLOOR, look: { skin: 2, hair: 8, pants: 1 }, speed: 2.7, kind: "stripper", sid: "rs2" },
    { room: SAPPHIRE_FLOOR, look: { skin: 4, hair: 3 }, speed: 2.4, kind: "stripper", male: true, nude: true, sid: "rsm" },
    // The Nugget casino — gamblers working the ground-floor gaming hall.
    { room: NUGGET, look: { skin: 2, hair: 6, shirt: 5, pants: 2, hat: 1 }, speed: 2.1 },
    { room: NUGGET, look: { skin: 4, hair: 1, shirt: 3, pants: 4, hat: 0 }, speed: 2.3 },
    { room: NUGGET, look: { skin: 6, hair: 3, shirt: 7, pants: 1, hat: 5 }, speed: 1.9 },
    { room: NUGGET, look: { skin: 1, hair: 5, shirt: 2, pants: 3, hat: 0 }, speed: 2.2 },
  ];
  // ── Bartenders: one behind every bar, pacing the back-bar strip and greeting
  // approaching patrons ("What can I get you?"). The drink MENU stays on the
  // BAR_ZONES "Order a drink" prompt — this is pure presence. Their strips sit
  // INSIDE the bar counters' merged colliders (players can't get back there),
  // so stepNpcs skips collision resolution for them.
  const bar = (id: string, floor: number, minX: number, maxX: number, minZ: number, maxZ: number): RoomSpec =>
    ({ id, name: id, floor, minX, maxX, minZ, maxZ });
  const BARTENDERS: { room: RoomSpec; look: Partial<AvatarLook>; faceRy: number }[] = [
    { room: bar("bar0", 0, -7, 7, 34.85, 35.25), look: { skin: 2, hair: 3, shirt: 6, pants: 0, hat: 2 }, faceRy: Math.PI },        // Sky Bar & Lounge
    { room: bar("bar1", 1, -12, -4, 34.9, 35.3), look: { skin: 5, hair: 6, shirt: 6, pants: 1, hat: 2 }, faceRy: Math.PI },        // Sky Lounge
    { room: bar("bar2", 2, -12, -4, 34.9, 35.3), look: { skin: 1, hair: 1, shirt: 6, pants: 0, hat: 2 }, faceRy: Math.PI },        // Penthouse Bar
    { room: bar("bar3", 3, -5, 5, 32.15, 32.65), look: { skin: 4, hair: 4, shirt: 6, pants: 1, hat: 2 }, faceRy: Math.PI },        // rooftop bar
    { room: bar("divebar", 0, -43.2, -42.2, -132, -116), look: { skin: 3, hair: 2, shirt: 6, pants: 2, hat: 2 }, faceRy: Math.PI / 2 }, // Rusty Anchor
    { room: bar("nuggetbar", 0, 49.4, 50.6, -147.5, -134.5), look: { skin: 6, hair: 5, shirt: 6, pants: 0, hat: 2 }, faceRy: Math.PI / 2 }, // Nugget Gold Rush Bar
    // Dance-club annex bars — one per level (club floors ride floorBaseY too).
    { room: bar("clubbar0", 0, 53, 61, 6.8, 7.28), look: { skin: 4, hair: 7, shirt: 6, pants: 1, hat: 0 }, faceRy: Math.PI },
    { room: bar("clubbar1", 1, 53, 61, 6.8, 7.28), look: { skin: 0, hair: 2, shirt: 6, pants: 2, hat: 0 }, faceRy: Math.PI },
    { room: bar("clubbar2", 2, 53, 61, 6.8, 7.28), look: { skin: 5, hair: 8, shirt: 6, pants: 0, hat: 0 }, faceRy: Math.PI },
    { room: bar("clubbar3", 3, 53, 61, 6.8, 7.28), look: { skin: 2, hair: 4, shirt: 6, pants: 1, hat: 0 }, faceRy: Math.PI },
  ];
  for (let i = 0; i < BARTENDERS.length; i++) {
    const b = BARTENDERS[i];
    const group = buildAvatar(b.look, { shadows: false });
    const y = floorBaseY(b.room.floor);
    const pos = randomPointInRoom(sc, b.room);
    group.position.set(pos.x, y, pos.z);
    group.rotation.y = b.faceRy;
    sc.scene.add(group);
    sc.npcs.push({
      group, pos, target: randomPointInRoom(sc, b.room), ry: b.faceRy,
      speed: 1.3, phase: i * 3 + 2, repath: 0, room: b.room,
      floor: b.room.floor, y, travels: false, climb: null, kind: "bartender", faceRy: b.faceRy,
    });
  }

  for (let i = 0; i < stripSpecs.length; i++) {
    const sp = stripSpecs[i];
    const group = buildAvatar(sp.look, { shadows: false });
    const pos = randomPointInRoom(sc, sp.room);
    group.position.copy(pos);
    let jiggle: THREE.Object3D[] | undefined;
    if (sp.kind === "topless" || sp.kind === "stripper") jiggle = addToplessExtras(group, SKINS[sp.look.skin ?? 0]?.color ?? 0xd6a06b, sp.male, sp.nude);
    sc.scene.add(group);
    const strip: StripperState | undefined = sp.kind === "stripper"
      ? { state: "roam", until: 0, cooldown: 6 + Math.random() * 8, amp: 0.85 + Math.random() * 0.35, idleStyle: STRIPPER_IDLE_STYLES[i % STRIPPER_IDLE_STYLES.length] }
      : undefined;
    sc.npcs.push({
      group, pos, target: randomPointInRoom(sc, sp.room), ry: 0,
      speed: sp.speed, phase: i * 2 + 1, repath: 0, room: sp.room,
      floor: 0, y: 0, travels: false, climb: null, kind: sp.kind, male: sp.male, sid: sp.sid, strip, jiggle,
    });
  }

  // ── Seated patrons: stationary, posed in a chair/booth/couch (no wandering) ──
  const seats: { x: number; z: number; ry: number; floor: number; lift: number; look: Partial<AvatarLook> }[] = [
    { x: -9, z: 24.4, ry: 0, floor: 0, lift: CHAIR, look: { skin: 2, hair: 4, shirt: 4, pants: 2, hat: 0 } },         // bar lounge table
    { x: 9, z: 24.4, ry: 0, floor: 0, lift: CHAIR, look: { skin: 5, hair: 1, shirt: 6, pants: 3, hat: 2 } },          // bar lounge table
    { x: -18, z: 25.6, ry: 0, floor: 0, lift: CHAIR, look: { skin: 3, hair: 6, shirt: 2, pants: 1, hat: 0 } },        // bar lounge table
    { x: -42, z: -19, ry: Math.PI / 2, floor: 0, lift: BOOTH, look: { skin: 1, hair: 2, shirt: 5, pants: 0, hat: 1 } }, // diner booth
    { x: -10, z: 18.6, ry: 0, floor: 3, lift: CHAIR, look: { skin: 4, hair: 5, shirt: 1, pants: 4, hat: 0 } },        // rooftop covered lounge
    { x: 10, z: 18.6, ry: 0, floor: 3, lift: CHAIR, look: { skin: 6, hair: 7, shirt: 7, pants: 1, hat: 5 } },         // rooftop covered lounge
    { x: -20, z: -11.0, ry: 0, floor: 3, lift: COUCH, look: { skin: 0, hair: 3, shirt: 3, pants: 0, hat: 3 } },       // rooftop couch
  ];
  for (let i = 0; i < seats.length; i++) {
    const s = seats[i];
    const group = buildAvatar(s.look, { shadows: false });
    const parts = group.userData.parts as SeatedParts | undefined;
    if (parts) {
      parts.leftLeg.rotation.x = -1.45; parts.rightLeg.rotation.x = -1.45; // thighs forward
      parts.leftKnee.rotation.x = 1.5; parts.rightKnee.rotation.x = 1.5;   // shins down
    }
    const y = floorBaseY(s.floor) + s.lift - SEAT_DROP;
    group.position.set(s.x, y, s.z);
    group.rotation.y = s.ry;
    sc.scene.add(group);
    const pos = new THREE.Vector3(s.x, y, s.z);
    sc.npcs.push({
      group, pos, target: pos.clone(), ry: s.ry, speed: 0, phase: i, repath: 1e9,
      room: ROOMS.find((r) => r.floor === s.floor) ?? ROOMS[0],
      floor: s.floor, y, travels: false, climb: null, seated: true,
    });
  }
}

export function npcPickTarget(sc: CasinoScene, n: Npc): THREE.Vector3 {
  const y = floorBaseY(n.floor);
  n.lastD = undefined; n.noProgressT = 0; // fresh leg → reset the no-progress watchdog
  if (n.kind === "bartender") {
    // Pace the back-bar strip and settle facing the patrons.
    n.dwellYaw = n.faceRy ?? Math.PI;
    const p = randomPointInRoom(sc, n.room);
    p.y = y;
    return p;
  }
  // Ring-sample a loiter point near (cx,cz), REJECTING samples the walker can't
  // actually reach: points across a box collider from the fixture (behind a bar
  // counter), or — with `facing` — on the far side of the fixture from the NPC
  // (across a round gaming table). An unreachable waypoint makes the walker
  // collision-slide around the obstacle with its heading chasing the target the
  // whole way — the "spinning in circles" bug. Null when every sample failed.
  const near = (cx: number, cz: number, rMin: number, rMax: number, facing = false): THREE.Vector3 | null => {
    for (let tries = 0; tries < 8; tries++) {
      const a = Math.random() * Math.PI * 2, r = rMin + Math.random() * (rMax - rMin);
      // GC: one scratch vector for the candidates; clone only the winner.
      const p = sc.npcPickScratch.set(cx + Math.cos(a) * r, y, cz + Math.sin(a) * r);
      sc.resolvePoint(p, y, false, n.floor);
      if (facing && (p.x - cx) * (n.pos.x - cx) + (p.z - cz) * (n.pos.z - cz) < 0) continue;
      if (sc.boxColliders.some((b) => b.floor === n.floor && segHitsBox(cx, cz, p.x, p.z, b.minX, b.minZ, b.maxX, b.maxZ))) continue;
      n.dwellYaw = Math.atan2(cx - p.x, cz - p.z);
      return p.clone();
    }
    return null;
  };
  // A leg that ended stuck BACKS OFF LOCALLY — a short hop in a random direction
  // with the path checked from where the walker actually stands.
  //
  // It used to call randomPointInRoom here, which was worse than the bug it fixed:
  // that function gives up after 24 rejected samples and returns ONE FIXED POINT
  // per room, so in a dense room every stalled walker converged on the same
  // coordinate, shoved each other apart, stalled again and re-picked it — a
  // permanent knot of NPCs spinning in one spot.
  //
  // The path check is the part the ring sampler never did: it only rejects
  // candidates whose path from the STATION crosses a collider, never from the
  // NPC's own position, which is why the walker could pick somewhere it had no
  // route to in the first place.
  if (n.avoidStations) {
    n.avoidStations = false;
    n.dwellYaw = undefined;
    for (let tries = 0; tries < 10; tries++) {
      const a = Math.random() * Math.PI * 2, r = 4 + Math.random() * 5;
      const p = new THREE.Vector3(n.pos.x + Math.cos(a) * r, y, n.pos.z + Math.sin(a) * r);
      sc.resolvePoint(p, y, false, n.floor);
      if (overAtriumVoid(p.x, p.z, n.floor) || inCirculationFootprint(p.x, p.z)) continue;
      if (sc.boxColliders.some((b) => b.floor === n.floor
        && segHitsBox(n.pos.x, n.pos.z, p.x, p.z, b.minX, b.minZ, b.maxX, b.maxZ))) continue;
      return p;
    }
    return randomPointInRoom(sc, n.room);
  }
  if (n.kind === "waitress") {
    const bars = BAR_ZONES.filter((b) => b.floor === n.floor && !b.strip);
    if (bars.length && Math.random() < 0.6) {
      const b = bars[Math.floor(Math.random() * bars.length)];
      const p = near(b.x, b.z, 1.6, 2.8); // zone points sit on the patron side, so accepted samples stay in front of the counter
      if (p) return p;
    }
  } else {
    const games = STATIONS.filter((s) => (s.floor ?? 0) === n.floor && s.room === n.room.id && !s.adminOnly);
    if (games.length && Math.random() < 0.8) {
      const s = games[Math.floor(Math.random() * games.length)];
      const p = near(s.x, s.z, 1.7, 2.5, true); // facing: never target the far side of the table
      if (p) return p;
    }
  }
  n.dwellYaw = undefined;
  return randomPointInRoom(sc, n.room);
}

export function stepNpcs(sc: CasinoScene, dt: number) {
  maybeWinReaction(sc);
  sc.npcTick = (sc.npcTick + 1) & 3;
  for (let ni = 0; ni < sc.npcs.length; ni++) {
    const n = sc.npcs[ni];
    if (n.seated) { n.group.visible = n.floor === sc.currentFloor; continue; } // static seated pose
    if (n.climb) { stepNpcClimb(sc, n, dt); continue; }
    // Strippers run their own roam/offer/lap/lead state machine (incl. pose).
    if (n.kind === "stripper") { stripclub.stepStripper(sc, n, dt); continue; }
    // PERF: plain wander/dwell NPCs on OTHER floors are invisible — tick them
    // every 4th frame, staggered (they wander a touch slower while unseen,
    // which is harmless; strippers/climbers above keep full rate for their
    // state machines, and visibility refreshes within 4 frames of a floor
    // change via the loop tail).
    if (n.floor !== sc.currentFloor && !n.approachPlayer && ((sc.npcTick + ni) & 3) !== 0) continue;
    // Hookers / waitresses may approach the player + say a line.
    if (n.kind === "hooker" || n.kind === "waitress" || n.kind === "bartender") updateNpcGreet(sc, n);
    const greeting = n.greetUntil != null && sc.clock.getElapsedTime() < n.greetUntil;
    let idle = greeting; // standing still sc frame (no walk cycle / bob)
    if (greeting) {
      // Stand + face the player (facing handled in updateNpcGreet); no wander.
    } else if (n.approachPlayer) {
      const dx = n.target.x - n.pos.x, dz = n.target.z - n.pos.z, d = Math.hypot(dx, dz);
      if (d > 0.05) {
        n.pos.x += (dx / d) * n.speed * dt;
        n.pos.z += (dz / d) * n.speed * dt;
        if (n.kind !== "bartender") sc.resolvePoint(n.pos, floorBaseY(n.floor), false, n.floor); // their strip sits inside the bar collider
        n.ry = lerpAngle(n.ry, Math.atan2(dx, dz), 0.2);
      }
    } else if (n.dwellUntil && sc.clock.getElapsedTime() < n.dwellUntil) {
      // Loitering by a game/entrypoint: hold position, face it, stand idle.
      // (NPCs spend most of their time parked at a machine, not walking — looks
      // natural and keeps per-frame avatar animation work low.)
      idle = true;
      if (n.dwellYaw != null) n.ry = lerpAngle(n.ry, n.dwellYaw, 0.12);
      maybeIdleGesture(sc, n); // occasional clap/wave/cheer fidget
    } else {
      n.dwellUntil = undefined;
      const dx = n.target.x - n.pos.x, dz = n.target.z - n.pos.z;
      const d = Math.hypot(dx, dz);
      n.repath -= dt;
      if (d < 0.6) {
        // Arrived → loiter here 8-20s (facing the game) before moving on.
        n.dwellUntil = sc.clock.getElapsedTime() + 8 + Math.random() * 12;
        idle = true;
      } else if (n.repath <= 0) {
        // A traveller may decide to ride the stairs to an adjacent floor instead.
        if (n.travels && Math.random() < 0.35) {
          const dir = pickNpcTravelDir(n.floor);
          if (dir !== 0) { beginNpcClimb(n, dir); continue; }
        }
        n.target = npcPickTarget(sc, n);
        n.repath = 10 + Math.random() * 8;
      } else {
        const before = n.pos.x + n.pos.z;
        const px = n.pos.x, pz = n.pos.z;
        n.pos.x += (dx / d) * n.speed * dt;
        n.pos.z += (dz / d) * n.speed * dt;
        // Bartenders pace a strip INSIDE the bar counter's merged collider —
        // resolving would eject them onto the patron floor.
        if (n.kind !== "bartender") sc.resolvePoint(n.pos, floorBaseY(n.floor), false, n.floor); // NPCs don't jump; collide on their own floor

        if (overAtriumVoid(n.pos.x, n.pos.z, n.floor)) {
          // About to step out over the open atrium void (no floor) — undo it and
          // route somewhere else instead of strolling across thin air.
          n.pos.x = px; n.pos.z = pz;
          n.avoidStations = true;
          n.target = npcPickTarget(sc, n); n.repath = 4 + Math.random() * 4;
        } else if (Math.abs(n.pos.x + n.pos.z - before) < 0.001 || npcStalled(n, d, dt)) {
          // Stuck dead on a wall/glass corner, OR still moving but not gaining any
          // ground on the target (collision-sliding around an unreachable waypoint
          // — the orbit/spin failure) → immediately pick a fresh open target.
          // Force OPEN FLOOR for that next target: re-rolling normally lands back
          // on a station 80% of the time, and next to the roped centre pit the
          // only one is the poker table at (0,0), so the walker just re-targets
          // what it already failed to reach and judders there indefinitely.
          n.avoidStations = true;
          n.target = npcPickTarget(sc, n); n.repath = 4 + Math.random() * 4;
        }
        n.ry = lerpAngle(n.ry, Math.atan2(dx, dz), 0.1);
      }
    }
    n.y = floorBaseY(n.floor);
    if (!idle) n.phase += dt * 9;
    // Secondary-motion wobble (ponytail/chest/bulge/genitals) on the working NPCs.
    // PERF: purely visual — skip it for NPCs hidden by the floor cull.
    if (n.group.visible) stripclub.stepJiggle(n.jiggle, n.phase, sc.clock.getElapsedTime(), dt);
    const bob = idle ? 0 : Math.abs(Math.sin(n.phase)) * 0.07;
    n.group.position.set(n.pos.x, n.y + bob, n.pos.z);
    n.group.rotation.y = n.ry;
    n.group.visible = npcVisible(sc, n);
    // Their AI/movement above always runs (so the floor stays alive); only the
    // visual limb posing is skipped while off-floor / not rendered.
    if (n.group.visible) {
      // PERF: distance-tiered animation LOD — far NPCs re-pose at half /
      // quarter rate, staggered so re-poses spread across frames. Limb swing
      // at 15-30 Hz is imperceptible at range; the position/bob update above
      // still runs every frame so their MOTION stays perfectly smooth.
      const ldx = n.pos.x - sc.pos.x, ldz = n.pos.z - sc.pos.z;
      const ld2 = ldx * ldx + ldz * ldz;
      const skipPose = ld2 > 1444 ? ((sc.npcTick + ni) & 3) !== 0 // >38u → 15 Hz
        : ld2 > 400 ? ((sc.npcTick + ni) & 1) !== 0               // >20u → 30 Hz
        : false;
      // PERF: distance-tiered DRAW-CALL LOD, on the same idea one tier out.
      // An avatar is ~13 meshes so its limbs can swing; past ~30u the swing is
      // invisible but the 13 draws are not. Swap to one baked mesh out there.
      // Built on first crossing, so an NPC that stays close never pays for it.
      const far = ld2 > NPC_LOD_DIST2;
      if (far !== n.lodFar) {
        if (far && n.lod === undefined) n.lod = buildAvatarLod(n.group);
        if (n.lod) {
          for (const p of n.lod.parts) p.visible = !far;
          for (const l of n.lod.lod) l.visible = far;
          n.lodFar = far;
        } else {
          n.lodFar = false; // nothing to collapse — keep posing it normally
        }
      }
      // Posing hidden limbs is wasted work; the baked stand-in doesn't move.
      if (n.lodFar) continue;
      if (!skipPose) {
      animateAvatar(n.group, n.phase, !idle);
      // Waitresses carry the tray: hold the right arm forward (static, so it
      // doesn't swing through the level tray) instead of the walk swing.
      if (n.kind === "waitress") {
        const parts = n.group.userData.parts as { rightArm: THREE.Object3D } | undefined;
        if (parts) { parts.rightArm.rotation.x = -1.15; parts.rightArm.rotation.z = 0; }
      } else if (n.gestureUntil != null) {
        // Active gesture (idle fidget or a win-celebration cheer) — applied
        // AFTER animateAvatar, which resets the arm roll each frame.
        const now = sc.clock.getElapsedTime();
        if (now < n.gestureUntil) {
          const parts = n.group.userData.parts as PoseParts | undefined;
          if (parts) applyEmotePose(parts, n.gestureId ?? "cheer", now);
        } else { n.gestureId = undefined; n.gestureUntil = undefined; }
      }
      }
    }
  }
  // Crowd reaction: nearby plain patrons gawk at an open-floor act (lap dance / facial) —
  // they rubberneck toward it and one occasionally calls out. (Private-room acts set no
  // spotlight, so the crowd only reacts to what's actually visible on the floor.)
  if (sc.actSpotlight) {
    const spx = sc.actSpotlight.x, spz = sc.actSpotlight.z, now = sc.clock.getElapsedTime();
    const near: Npc[] = [];
    for (const n of sc.npcs) {
      if (n.kind || n.seated || n.floor !== 0 || n.climb) continue; // plain patrons only
      const dx = spx - n.pos.x, dz = spz - n.pos.z, d = Math.hypot(dx, dz);
      if (d > 9 || d < 1) continue;
      n.ry = lerpAngle(n.ry, Math.atan2(dx, dz), 0.08); // turn toward the show
      n.group.rotation.y = n.ry;
      if (!n.bubble) near.push(n);
    }
    // REAL players standing nearby are part of the crowd too — they make the show
    // hotter (and tip bigger) exactly like the NPC gawkers. (The performer's own
    // client owns this meter, so a watcher boosts whoever they're watching.)
    let remoteNear = 0;
    for (const rec of sc.remotes.values()) {
      if (rec.floor !== 0) continue;
      const d = Math.hypot(spx - rec.group.position.x, spz - rec.group.position.z);
      if (d > 9 || d < 1) continue;
      remoteNear++;
    }
    if (near.length && now > sc.nextWatchReact) {
      stripclub.sayBubble(sc, near[(Math.random() * near.length) | 0], WATCH_LINES[(Math.random() * WATCH_LINES.length) | 0], 2.4);
      sc.nextWatchReact = now + 1.6 + Math.random() * 2.4;
    }
    sc.actHype = Math.min(1, sc.actHype + dt * (0.05 + (near.length + remoteNear) * 0.06)); // crowd builds the meter
  } else {
    sc.actHype = Math.max(0, sc.actHype - dt * 0.5); // cools off when the show stops
    // No local show, but a REAL player may be performing an open-floor lap dance
    // nearby — turn local NPC heads toward it so the room reacts to their show too.
    // (Head-turn only: this never drives the local hype meter / crowd tip, so a
    // watcher can't farm a tip off someone else's show.)
    stripclub.gawkAtRemoteShow(sc);
  }
  // Drive the HUD applause/tip meter (only while there's a show + lingering hype).
  const showMeter = sc.actSpotlight != null || sc.actHype > 0.02;
  if (showMeter) { sc.opts.onActHype?.(sc.actHype); sc.actHypeShown = true; }
  else if (sc.actHypeShown) { sc.opts.onActHype?.(null); sc.actHypeShown = false; }
  // Generic patrons have no greet loop, so follow + expire their reaction bubbles here.
  const tnow = sc.clock.getElapsedTime();
  for (const n of sc.npcs) {
    if (!n.bubble || n.kind) continue;
    n.bubble.position.set(n.group.position.x, n.group.position.y + 2.55, n.group.position.z);
    if (n.greetUntil != null && tnow > n.greetUntil) stripclub.clearBubble(sc, n);
  }
  // PERF: the O(n²) pair separation every 2nd frame — the soft push converges
  // identically, half the cost.
  if ((sc.npcTick & 1) === 0) separateNpcs(sc);
}

/** Soft mutual separation so NPCs don't walk through each other or the player — and give a
 *  wide berth to an in-progress act. The ENGAGED stripper is exempt (her position is driven
 *  by the act). Allocation-free; O(n²) over a couple dozen NPCs. */
export function separateNpcs(sc: CasinoScene) {
  const fl = sc.currentFloor, list = sc.npcs;
  const acting = sc.actCam != null; // an intimate act is running near the player
  for (let i = 0; i < list.length; i++) {
    const a = list[i];
    if (a.seated || a.climb || a.floor !== fl || a === sc.engagedStripper) continue;
    let moved = false;
    for (let j = i + 1; j < list.length; j++) {
      const b = list[j];
      if (b.seated || b.climb || b.floor !== fl || b === sc.engagedStripper) continue;
      const dx = a.pos.x - b.pos.x, dz = a.pos.z - b.pos.z, d2 = dx * dx + dz * dz;
      const min = 0.62;
      if (d2 < min * min && d2 > 1e-5) {
        const d = Math.sqrt(d2), push = (min - d) * 0.5, nx = dx / d, nz = dz / d;
        a.pos.x += nx * push; a.pos.z += nz * push; b.pos.x -= nx * push; b.pos.z -= nz * push;
        moved = true;
      }
    }
    // Keep clear of the player (and extra clear of an act happening at the player).
    const pdx = a.pos.x - sc.pos.x, pdz = a.pos.z - sc.pos.z, pd2 = pdx * pdx + pdz * pdz;
    const pmin = acting ? 1.8 : 0.7;
    if (pd2 < pmin * pmin && pd2 > 1e-5) {
      const pd = Math.sqrt(pd2), push = (pmin - pd) * 0.6;
      a.pos.x += (pdx / pd) * push; a.pos.z += (pdz / pd) * push; moved = true;
    }
    if (moved) sc.resolvePoint(a.pos, floorBaseY(a.floor), false, a.floor); // re-settle off walls
  }
  // Sync group x/z to the nudged positions (keep each NPC's own bob in .y).
  for (const n of list) {
    if (n.seated || n.climb || n.floor !== fl || n === sc.engagedStripper) continue;
    n.group.position.x = n.pos.x; n.group.position.z = n.pos.z;
  }
}

/** While loitering, an NPC occasionally plays a short gesture so the crowd
 *  reads as alive rather than a row of mannequins. */
export function maybeIdleGesture(sc: CasinoScene, n: Npc) {
  const now = sc.clock.getElapsedTime();
  if (n.gestureUntil != null && now < n.gestureUntil) return; // mid-gesture
  if (n.nextGesture == null) { n.nextGesture = now + 3 + Math.random() * 16; return; }
  if (now < n.nextGesture) return;
  n.gestureId = IDLE_GESTURES[(Math.random() * IDLE_GESTURES.length) | 0];
  n.gestureUntil = now + 2.5 + Math.random() * 2.5;
  n.nextGesture = now + 12 + Math.random() * 20;
}

/** Every so often someone "wins" — the winner and the patrons around them
 *  throw their hands up and cheer. Purely cosmetic floor energy. */
export function maybeWinReaction(sc: CasinoScene) {
  const now = sc.clock.getElapsedTime();
  if (now < sc.winReactAt) { if (sc.winReactAt === 0) sc.winReactAt = now + 10; return; }
  sc.winReactAt = now + 16 + Math.random() * 24; // a "win" roughly every 16-40s
  const here = sc.npcs.filter((n) => !n.seated && !n.kind && n.floor === sc.currentFloor && n.dwellUntil);
  if (here.length < 2) return;
  const winner = here[(Math.random() * here.length) | 0];
  for (const n of here) {
    if (Math.hypot(n.pos.x - winner.pos.x, n.pos.z - winner.pos.z) > 9) continue;
    n.gestureId = "cheer";
    n.gestureUntil = now + 3 + Math.random() * 2;
    n.nextGesture = now + 16;
  }
}

/** Working-girl / waitress behaviour: when the player is close (and off
 *  cooldown), a chance to walk over and say a line / offer a beer. */
export function updateNpcGreet(sc: CasinoScene, n: Npc) {
  const now = sc.clock.getElapsedTime();
  const dp = Math.hypot(n.pos.x - sc.pos.x, n.pos.z - sc.pos.z);
  // The speech bubble lives in the overlay (label) scene so GTAO can't blacken
  // it; follow the NPC each frame since it isn't parented to them.
  if (n.bubble) n.bubble.position.set(n.group.position.x, n.group.position.y + 2.55, n.group.position.z);
  if (n.greetUntil != null) {
    if (now < n.greetUntil) {
      n.ry = lerpAngle(n.ry, Math.atan2(sc.pos.x - n.pos.x, sc.pos.z - n.pos.z), 0.2);
      return;
    }
    if (n.bubble) {
      sc.labelScene.remove(n.bubble);
      n.bubble.material.map?.dispose(); n.bubble.material.dispose();
      n.bubble = undefined;
    }
    n.greetUntil = undefined;
    n.greetCooldown = now + 12;
  }
  if (n.approachPlayer) {
    n.target.set(sc.pos.x, 0, sc.pos.z); // chase the player
    if (dp < 2.3) {
      n.approachPlayer = false;
      n.greetUntil = now + 3.2;
      const lines = n.kind === "bartender"
        ? ["What can I get you? 🍸", "Welcome in! What'll it be?", "Thirsty? First one's cold 🍺", "Take a seat — I'll fix you up 🥃", "Evenin'! Drink menu's open 🍹"]
        : n.kind === "hooker"
        ? ["Hey baby 💋", "Hey there 😘", "Lookin' good 💋"]
        : n.kind === "stripper"
        ? ["Hey boo 💋", "Buy me a drink, baby? 🍸", "Lookin' good tonight 😘", "Come say hi, honey 💕", "Like what you see? 😉"]
        : ["Want a beer? 🍺", "Thirsty, hon? 🍺", "Cold one? 🍻"];
      const bubble = makeBubbleSprite(lines[Math.floor(Math.random() * lines.length)]);
      bubble.position.set(n.group.position.x, n.group.position.y + 2.55, n.group.position.z);
      sc.labelScene.add(bubble); n.bubble = bubble;
    }
    return;
  }
  if (n.floor === sc.currentFloor && dp < 6.5 && now > (n.greetCooldown ?? 0)) {
    if (Math.random() < 0.2) { n.approachPlayer = true; n.greetCooldown = now + 25; }
    else { n.greetCooldown = now + 7; }
  }
}

/** Pick a stair direction (up/down) a traveller can take from `floor`, or 0. */
export function pickNpcTravelDir(floor: number): -1 | 0 | 1 {
  const opts: (1 | -1)[] = [];
  if (floor < NPC_TOP_FLOOR) opts.push(1);
  if (floor > 0) opts.push(-1);
  return opts.length ? opts[Math.floor(Math.random() * opts.length)] : 0;
}

/** Send a traveller toward the stair entry, then onto the ramp. */
export function beginNpcClimb(n: Npc, dir: 1 | -1) {
  const entryZ = dir > 0 ? NPC_STAIR_BOTTOM_Z : NPC_STAIR_TOP_Z;
  n.climb = { dir, onStair: false, exitZ: dir > 0 ? NPC_STAIR_TOP_Z : NPC_STAIR_BOTTOM_Z };
  n.target.set(NPC_STAIR_X, floorBaseY(n.floor), entryZ);
}

/** Walk a travelling NPC to the stairs, up/down the ramp, and onto the next floor. */
export function stepNpcClimb(sc: CasinoScene, n: Npc, dt: number) {
  const c = n.climb!;
  if (!c.onStair) {
    const dx = n.target.x - n.pos.x, dz = n.target.z - n.pos.z;
    const d = Math.hypot(dx, dz);
    if (d < 1.2) { c.onStair = true; }
    else {
      const before = n.pos.x + n.pos.z;
      n.pos.x += (dx / d) * n.speed * dt;
      n.pos.z += (dz / d) * n.speed * dt;
      sc.resolvePoint(n.pos, floorBaseY(n.floor), false, n.floor);
      n.ry = lerpAngle(n.ry, Math.atan2(dx, dz), 0.15);
      // Stuck en route to the stairs (e.g. on the glass corner) → abort the trip.
      if (Math.abs(n.pos.x + n.pos.z - before) < 0.0005) {
        n.climb = null; n.target = randomPointInRoom(sc, n.room); n.repath = 4 + Math.random() * 4;
      }
    }
    n.y = floorBaseY(n.floor);
  } else {
    // Follow the stair track (centre x, z toward the exit); height from the ramp.
    n.pos.x += (NPC_STAIR_X - n.pos.x) * Math.min(1, dt * 4);
    const dzz = c.exitZ - n.pos.z;
    const step = n.speed * dt * 0.9;
    n.pos.z += Math.sign(dzz) * Math.min(step, Math.abs(dzz));
    n.ry = lerpAngle(n.ry, Math.atan2(NPC_STAIR_X - n.pos.x, dzz || c.dir), 0.15);
    const s = stairAt(n.pos.x, n.pos.z, n.y, n.floor);
    n.y = s ? s.y : floorBaseY(n.floor);
    if (Math.abs(n.pos.z - c.exitZ) < 0.4) {
      // Stepped off onto the next floor.
      n.floor += c.dir;
      n.y = floorBaseY(n.floor);
      n.pos.set(NPC_STAIR_X, n.y, c.exitZ);
      n.room = ROOMS.find((r) => r.id === NPC_ZONE_ROOM[n.floor]) ?? n.room;
      n.climb = null;
      n.target = randomPointInRoom(sc, n.room);
      n.repath = 5 + Math.random() * 5;
    }
  }
  n.phase += dt * 9;
  n.group.position.set(n.pos.x, n.y + Math.abs(Math.sin(n.phase)) * 0.07, n.pos.z);
  n.group.rotation.y = n.ry;
  n.group.visible = npcVisible(sc, n);
  if (n.group.visible) animateAvatar(n.group, n.phase, true); // skip posing when off-floor
}

/** Show a patron on the player's floor (or mid-stair within one storey of it). */
/** Past this (squared) distance an NPC renders as one baked mesh instead of ~13
 *  jointed ones. 30u: comfortably beyond where limb swing reads, and inside the
 *  fog start (40) so the swap never happens in clear view. */
export const NPC_LOD_DIST2 = 30 * 30;

export function npcVisible(sc: CasinoScene, n: Npc): boolean {
  return n.floor === sc.currentFloor || Math.abs(n.y - floorBaseY(sc.currentFloor)) < FLOOR_RISE;
}

export function randomPointInRoom(sc: CasinoScene, r: RoomSpec): THREE.Vector3 {
  const pad = 2.4;
  const y = floorBaseY(r.floor);
  for (let tries = 0; tries < 24; tries++) {
    const x = THREE.MathUtils.lerp(r.minX + pad, r.maxX - pad, Math.random());
    const z = THREE.MathUtils.lerp(r.minZ + pad, r.maxZ - pad, Math.random());
    const ok =
      !overAtriumVoid(x, z, r.floor) &&
      !inCirculationFootprint(x, z) &&
      STATIONS.every((s) => (s.floor ?? 0) !== r.floor || Math.hypot(x - s.x, z - s.z) > 3.5) &&
      !sc.boxColliders.some((b) => b.floor === r.floor
        && x > b.minX - 0.8 && x < b.maxX + 0.8 && z > b.minZ - 0.8 && z < b.maxZ + 0.8);
    if (ok) return new THREE.Vector3(x, y, z);
  }
  // Fallback: an interior point, RANDOMISED. It used to be a single fixed
  // coordinate per room, which turns into an attractor the moment more than one
  // walker falls through to it — they pile onto the same spot and jostle. Kept
  // off the room centre because the mezzanines are centred on the atrium void,
  // so their centre is the hole.
  return new THREE.Vector3(
    THREE.MathUtils.lerp(r.minX + pad, r.maxX - pad, 0.15 + Math.random() * 0.3),
    y,
    THREE.MathUtils.lerp(r.minZ + pad, r.maxZ - pad, 0.2 + Math.random() * 0.6),
  );
}

/** True if (x,z) is over (or within `pad` of) the open atrium void — which is a
 *  hole in the upper floors, so NPCs must never target or stand there. */
export function overAtriumVoid(x: number, z: number, floor: number, pad = 1.5): boolean {
  if (floor < 1) return false; // floor 0 is the solid VIP pit, not the void
  return x > ATRIUM_VOID.minX - pad && x < ATRIUM_VOID.maxX + pad
    && z > ATRIUM_VOID.minZ - pad && z < ATRIUM_VOID.maxZ + pad;
}

/** True if (x,z) is inside a stair or elevator footprint. The glass shells only
 *  add thin perimeter colliders, so the enclosed space under a staircase reads
 *  as "open" to the random-point test — without this, wanderers spawn/target the
 *  dead space beneath the stairs and get trapped behind the glass. NPCs that
 *  actually ride the stairs use the dedicated climb path (NPC_STAIR_X), not sc. */
export function inCirculationFootprint(x: number, z: number, pad = 1.0): boolean {
  for (const s of STAIR_SPECS) {
    if (x > s.minX - pad && x < s.maxX + pad && z > s.minZ - pad && z < s.maxZ + pad) return true;
  }
  for (const e of ELEVATOR_SPECS) {
    if (x > e.minX - pad && x < e.maxX + pad && z > e.minZ - pad && z < e.maxZ + pad) return true;
  }
  return false;
}
