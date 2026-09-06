// Crosswalk button audio, proximity-gated and driven by the scene each frame (it
// passes the distance to the NEAREST button + whether that crossing currently
// shows WALK). WebAudio buffer playback from /sounds/; respects the global
// mute/volume. No-op until something is actually in range.
//
// The two world styles signal completely differently, because the real ones do:
//
//   vegas — Polara APS. Two faint layers: a "locator tone" once a second so you
//     can find the button at all, kept low; and a "walk on" chirp looped with a
//     1.5s gap while WALK is lit. Both were halved (2026-07-24) — they carried
//     too far over the rest of the street mix.
//
//   anime — SILENT, because there is no crossing. The boulevard is a pedestrian
//     mall in this style (decor/mall.ts): no cars, no signals, no zebra. The
//     cuckoo that used to call here on a fixed 2-second walk cycle was the right
//     sound for a Japanese crossing and is the wrong sound for a car-free
//     avenue, where it would be chiming at nothing on a two-second loop.
//     buildCrosswalks/buildIntersectionSignals return early too, so nothing even
//     calls this with walkActive — the guard is belt and braces.
//
// Style is fixed for the life of a scene, and stopCrosswalkAudio() runs on scene
// teardown, so which buffers get fetched is decided once per scene.

import { isAnime } from "./worldStyle";

let ctx: AudioContext | null = null;
let master: GainNode | null = null;
let toneBuf: AudioBuffer | null = null;
let walkBuf: AudioBuffer | null = null;
let loading = false;

const MUTE_KEY = "activity-muted";
const VOL_KEY = "activity-volume";
function userVol(): number {
  if (localStorage.getItem(MUTE_KEY) === "1") return 0;
  const v = parseInt(localStorage.getItem(VOL_KEY) ?? "100", 10);
  return Number.isFinite(v) ? Math.max(0, Math.min(200, v)) / 100 : 1;
}

let lastTone = -10;   // ctx time the locator tone last fired
let walkNextAt = 0;   // ctx time the next walk-loop may start

/** Have the clips finished loading? Only vegas ever gets this far. */
function ready(): boolean {
  return !!(toneBuf && walkBuf);
}

function ensure(): boolean {
  if (ctx && ready()) { if (ctx.state === "suspended") void ctx.resume(); return true; }
  if (!ctx) {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) return false;
    ctx = new Ctor();
    master = ctx.createGain(); master.gain.value = 1;
    const comp = ctx.createDynamicsCompressor();
    master.connect(comp); comp.connect(ctx.destination);
  }
  if (!loading && !ready()) {
    loading = true;
    const load = (url: string) => fetch(url).then((r) => r.arrayBuffer()).then((b) => ctx!.decodeAudioData(b));
    Promise.all([load("/sounds/tone1.ogg"), load("/sounds/walkon.ogg")])
      .then(([a, b]) => { toneBuf = a; walkBuf = b; })
      .catch((e) => console.warn("[crosswalkAudio] load failed", e));
  }
  if (ctx.state === "suspended") void ctx.resume();
  return ready();
}

function playBuf(buf: AudioBuffer, gain: number): void {
  if (!ctx || !master) return;
  const src = ctx.createBufferSource(); src.buffer = buf;
  const g = ctx.createGain(); g.gain.value = gain;
  src.connect(g); g.connect(master); src.start();
  // Drop the finished nodes from the graph (tone fires once/sec near a crossing —
  // without this, zombie source+gain nodes pile up for as long as you linger).
  src.onended = () => { src.disconnect(); g.disconnect(); };
}

/** dist = world units to the nearest crosswalk button; walkActive = that crossing's
 *  WALK is lit. Call every frame. */
export function updateCrosswalkAudio(dist: number, walkActive: boolean): void {
  if (isAnime()) return; // pedestrian mall — nothing to signal (see the note above)
  const prox = Math.max(0, 1 - dist / 15); // 1 at the button → 0 by ~15u
  if (prox <= 0.02) { walkNextAt = 0; return; }
  if (!ensure() || !ctx) return;
  const v = userVol();
  if (v <= 0) return;
  const t = ctx.currentTime;

  if (toneBuf && t - lastTone >= 1.0) { lastTone = t; playBuf(toneBuf, prox * 0.04 * v); } // locator: once/sec, very low
  if (walkActive && walkBuf) {
    if (t >= walkNextAt) { walkNextAt = t + walkBuf.duration + 1.5; playBuf(walkBuf, prox * 0.11 * v); } // loop + 1.5s gap
  } else {
    walkNextAt = 0; // start immediately when WALK next comes on
  }
}

export function stopCrosswalkAudio(): void {
  if (ctx) { void ctx.close(); ctx = null; master = null; toneBuf = walkBuf = null; loading = false; }
  lastTone = -10; walkNextAt = 0;
}
