// Third-person camera: follow, collision clamp, table/slot focus framing.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.




import * as machines from "./machines";
import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { BUILD_H, WORLD, floorBaseY, roomAt } from "../../layout";
import { STRIP_CAM_ROOMS } from "../CasinoScene";

export function updateCamera(sc: CasinoScene, snap: boolean) {
  const sin = Math.sin(sc.yaw), cos = Math.cos(sc.yaw);
  const f = sc.tableFocus;
  // Peeing in a stall → POV looking down at his own crotch + the stream. The camera sits
  // just in FRONT of his chest (so his torso doesn't block the view) and looks back-down.
  if (sc.peeCam && !f) {
    const fx = Math.sin(sc.bodyYaw), fz = Math.cos(sc.bodyYaw);
    const py = sc.posY ?? 0;
    // High at the chin, looking DOWN-FORWARD at the forward-angled member + stream (the penis
    // sticks out front, so aiming forward clears the chest/thighs that were filling the view).
    sc.camera.position.set(sc.pos.x + fx * 0.1, py + 1.42, sc.pos.z + fz * 0.1);
    sc.camera.lookAt(sc.pos.x + fx * 0.44, py + 0.4, sc.pos.z + fz * 0.44);
    return;
  }
  // While riding the lift, pull the camera into the cab so it doesn't jam
  // against the shaft glass / feel clunky.
  const ride = sc.ridingElevator >= 0 ? sc.elevators[sc.ridingElevator] : null;
  // Orbit centre: the table (in-world games) or the player. Smooth the free-roam
  // centre so a collision push (resolvePoint shoving pos sideways when you brush a
  // wall/machine) doesn't jerk the camera.
  // During an intimate act the camera FRAMES THE STRIPPER (orbit centred on her), not the
  // player — so you see her whole body / the action instead of the wide room.
  const ac = (f || ride) ? null : sc.actCam;
  const fx = f ? f.x : ac ? ac.x : sc.pos.x;
  const fz = f ? f.z : ac ? ac.z : sc.pos.z;
  if (snap || f) { sc.camCx = fx; sc.camCz = fz; }
  else { const k = ac ? 0.16 : 0.5; sc.camCx += (fx - sc.camCx) * k; sc.camCz += (fz - sc.camCz) * k; } // smooth her thrust/bounce jitter
  const cx = f ? f.x : sc.camCx;
  const cz = f ? f.z : sc.camCz;
  const cy = f ? floorBaseY(f.floor) : ac ? ac.baseY : sc.posY;
  // Table view sits closer + steeper so the cards fill the frame; free-roam
  // pitch raises/lowers the camera so you can pan to the ceiling or the floor.
  // ACT CAM: a CLOSE orbit on the contact point between the bodies (genital/join height),
  // low so genitals/boobs are in frame for every position. Pull in a touch on the climax.
  const z = f || ride ? 0 : sc.cinemaZoom;
  const dist = ac ? (2.5 - z * 0.5) : (f ? 4.3 * f.zoom : ride ? 2.8 : 6.5) * (1 - z * 0.42); // close, full-body framing
  const baseHeight = ac ? (0.9 - z * 0.15) : (f ? 4.8 * f.zoom : ride ? 2.2 : 4.2) - z * 0.5; // low, near the join
  const horiz = dist * Math.cos(sc.pitch * 0.8);
  const height = baseHeight + dist * Math.sin(sc.pitch);
  const desired = sc.camDesired.set(cx - sin * horiz, cy + height, cz - cos * horiz); // reused scratch — no per-frame alloc
  // Subtle walk bob: a gentle vertical sway while on foot (not at a table /
  // in the lift), at twice the stride rate. Kept small so it adds life without
  // inducing motion sickness on the third-person orbit camera.
  if (!f && !ride && sc.moving) desired.y += Math.sin(sc.phase * 2) * 0.045;
  // Climax shake: a brief positional jitter on top of the framing.
  if (sc.cinemaShake > 0.001 && !f && !ride) {
    const t = sc.clock.getElapsedTime(), s = sc.cinemaShake * 0.07;
    desired.x += (Math.sin(t * 47) + Math.sin(t * 71)) * s;
    desired.y += Math.sin(t * 59) * s * 0.8;
    desired.z += (Math.sin(t * 53) + Math.sin(t * 67)) * s;
  }
  // Constrain the camera's *target* (not its post-lerp position) so it eases to
  // a valid spot instead of being hard-snapped every frame. Hard-clamping the
  // position made the view jump whenever the room under the player flips — which
  // happens when you press against a half-wall divider that sits on a room
  // boundary (roomAt() toggles between the two rooms it separates). Easing the
  // clamped target absorbs that flip into a smooth glide.
  if (ride) {
    // Confine the camera to the cab interior (at the cab's live height).
    const s = ride.b.spec, m = 0.35;
    desired.x = THREE.MathUtils.clamp(desired.x, s.minX + m, s.maxX - m);
    desired.z = THREE.MathUtils.clamp(desired.z, s.minZ + m, s.maxZ - m);
    desired.y = THREE.MathUtils.clamp(desired.y, ride.y + 1.0, ride.y + 3.0);
  } else {
    // Keep the camera inside the player's current room so it can't clip through
    // walls or the ceiling when you pan around. Hysteresis: only switch the
    // clamp-room once you're clearly INSIDE a new room — grazing a divider on a
    // room boundary used to flip roomAt() and shove the camera sideways (the
    // "brushing a wall turns the view" annoyance).
    const here = roomAt(sc.pos.x, sc.pos.z, sc.currentFloor);
    const insideNew = here != null
      && sc.pos.x > here.minX + 1 && sc.pos.x < here.maxX - 1
      && sc.pos.z > here.minZ + 1 && sc.pos.z < here.maxZ - 1;
    if (here && (insideNew || sc.camRoom == null || sc.camRoom.floor !== sc.currentFloor)) sc.camRoom = here;
    // Only clamp while you're actually inside a room — out on the open street
    // (no room) the camera must roam free instead of being trapped in the plaza.
    const room = here ? sc.camRoom : null;
    // Compute the clamp TARGET box (unconstrained = the world box + open sky).
    let tMinX = WORLD.minX, tMaxX = WORLD.maxX, tMinZ = WORLD.minZ, tMaxZ = WORLD.maxZ, tCeil = 1e6;
    if (room) {
      const m = 0.5; // inset off the wall faces
      tMinX = room.minX + m; tMaxX = room.maxX - m;
      tMinZ = room.minZ + m; tMaxZ = room.maxZ - m;
      // Open-air rooftop has no ceiling to clamp against — let the view rise to the sky.
      if (!room.open) tCeil = (room.ceilingY ?? floorBaseY(room.floor) + BUILD_H) - 0.6;
    } else {
      // Strip buildings aren't global ROOMS, so roomAt() is null inside them and the
      // camera would clip out through the walls. The strip RESTROOMS are tight rooms
      // tucked inside those buildings — check them FIRST so the camera is pulled into
      // the small room with you (otherwise it floats out in the building looking in).
      // Then fall back to the building interior; out on the open street neither
      // matches and the camera roams free.
      const bath = sc.bathrooms?.stripRooms.find((r) => r.floor === sc.currentFloor
        && sc.pos.x > r.minX && sc.pos.x < r.maxX && sc.pos.z > r.minZ && sc.pos.z < r.maxZ);
      const sr = bath ?? STRIP_CAM_ROOMS.find((r) => sc.pos.x > r.minX && sc.pos.x < r.maxX && sc.pos.z > r.minZ && sc.pos.z < r.maxZ);
      if (sr) {
        const m = bath ? 0.35 : 0.5;
        tMinX = sr.minX + m; tMaxX = sr.maxX - m;
        tMinZ = sr.minZ + m; tMaxZ = sr.maxZ - m;
        tCeil = sr.ceil - (bath ? 0.4 : 0.6);
      }
    }
    // Glide the APPLIED bounds toward the target instead of jumping — crossing a
    // doorway swaps the clamp room (and often the ceiling height) in one frame,
    // which used to lurch the camera. Same per-frame easing style as the position
    // lerp below; snap (teleports/spawn) applies the box immediately.
    let b = sc.camBounds;
    if (snap || !b) b = sc.camBounds = { minX: tMinX, maxX: tMaxX, minZ: tMinZ, maxZ: tMaxZ, ceilY: tCeil };
    else {
      const k = 0.14;
      b.minX += (tMinX - b.minX) * k; b.maxX += (tMaxX - b.maxX) * k;
      b.minZ += (tMinZ - b.minZ) * k; b.maxZ += (tMaxZ - b.maxZ) * k;
      // The sky-high "no ceiling" target would make the eased ceiling crawl for
      // seconds — snap the RELEASE (higher ceiling / outdoors) and only ease the
      // tightening direction, which is the one that lurched.
      b.ceilY = tCeil > b.ceilY ? tCeil : b.ceilY + (tCeil - b.ceilY) * k;
    }
    desired.x = THREE.MathUtils.clamp(desired.x, b.minX, b.maxX);
    desired.z = THREE.MathUtils.clamp(desired.z, b.minZ, b.maxZ);
    if (desired.y > b.ceilY) desired.y = b.ceilY;
    // Don't let the third-person camera dip below the current floor (e.g. near
    // the upstairs balcony edge, where it could clip through the slab). The act cam is
    // allowed lower so it can frame the genitals from a near-level angle.
    const minY = floorBaseY(sc.currentFloor) + (ac ? 0.45 : 1.0);
    if (desired.y < minY) desired.y = minY;
  }
  if (snap) sc.camera.position.copy(desired);
  else sc.camera.position.lerp(desired, ride ? 0.3 : 0.18);
  if (f) {
    // Look straight at the felt so the dealt cards are centred.
    sc.camera.lookAt(cx, cy + 0.7, cz);
  } else if (ac) {
    // Look at the contact point (~genital/join height); pitch tilts up her body to the
    // boobs/face or down to the genitals.
    sc.camera.lookAt(cx, cy + 0.72 - sc.pitch * 1.5, cz);
  } else {
    // Look target drops as you pitch up so the view tilts skyward. Aim at the
    // SMOOTHED orbit centre (camCx/camCz), not raw pos — the camera position is
    // eased, but aiming at raw pos meant every resolvePoint nudge (brushing a
    // wall / doorframe) instantly swung the view around the 2-unit-away target.
    const lookY = sc.posY + 1.4 - sc.pitch * 2.2;
    sc.camera.lookAt(cx + sin * 2, lookY, cz + cos * 2);
  }
}

/** Frame an in-world game table from a good overhead angle (smooth pan).
 *  `zoom` < 1 pulls the camera in closer (Video Poker's shrunken 5-card row). */
export function focusTable(sc: CasinoScene, x: number, z: number, floor: number, zoom = 1, ry = 0) {
  sc.tableFocus = { x, z, floor, zoom, ry };
  sc.pitch = 0.82; // steep downward tilt for the overhead card view
  // Snap to a CANONICAL orientation so every table reads the same regardless of
  // the approach direction: with the station's facing folded in (yaw = π + ry),
  // far-side cards (dealer/banker, local dz<0) sit at the TOP of frame and the
  // player's (dz>0) at the bottom, with the hand spread horizontally along the
  // table's LONG axis. Without the ry term a rotated table (e.g. the hall Video
  // Poker at ry=π/2) had its card row running across the short axis, hanging
  // off both felt edges.
  sc.yaw = Math.PI + ry;
  // Seat the avatar on the table's near (camera) side and face the felt, so it
  // never clips through the table / cards.
  sc.pos.x = x + Math.sin(ry) * 2.2;
  sc.pos.z = z + Math.cos(ry) * 2.2;
  sc.bodyYaw = Math.PI + ry;
}

/** Frame an upright slot cabinet front-on: the player steps up to the machine
 *  and the camera looks over their shoulder at the reel window. `ry` is the
 *  cabinet's facing (station ry), so this works for any bank orientation. */
export function focusSlot(sc: CasinoScene, x: number, z: number, floor: number, ry: number, zoom = 0.5) {
  sc.tableFocus = { x, z, floor, zoom, ry };
  sc.pitch = -0.05; // fractionally up-tilted so the payline row reads face-on
  sc.yaw = ry + Math.PI; // camera on the cabinet's front side, looking back at it
  const fx = Math.sin(ry), fz = Math.cos(ry);
  // Stand a step to the machine's side (like working the handle) so the avatar
  // doesn't block the camera's view of the reel window.
  sc.pos.x = x + fx * 1.5 + Math.cos(ry) * 0.55;
  sc.pos.z = z + fz * 1.5 - Math.sin(ry) * 0.55;
  sc.bodyYaw = ry + Math.PI; // face the machine
}

/** Return to the normal third-person follow camera. */
export function clearTableFocus(sc: CasinoScene) {
  sc.tableFocus = null;
  sc.pitch = 0;
  machines.clearRoulette(sc);
  machines.clearTableAnims(sc);
  machines.clearMinesBoard(sc);
}
