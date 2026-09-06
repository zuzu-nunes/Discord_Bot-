// Asset-free casino-floor soundscape, synthesized with WebAudio (same mute/
// volume contract as ../../clubAudio). A continuous low murmur bed plus three
// sparse, randomized SFX layers — slot jingles/coins, roulette-ball rattle, and
// chip/card clicks — whose volumes are driven by how close the player is to the
// nearest machine of that type on their floor. The scene calls updateCasino-
// Ambience() each frame with those distances; we map distance → gain here, so it
// reads like 3D positional sound without a node per cabinet.

import { isAnime } from "./worldStyle";

let ctx: AudioContext | null = null;
let bed: GainNode | null = null;        // master bus (post user-volume)
let slotBus: GainNode | null = null;    // per-layer gains the scheduler reads
let wheelBus: GainNode | null = null;
let tableBus: GainNode | null = null;
let murmurGain: GainNode | null = null;
let murmurSrc: AudioBufferSourceNode | null = null;
let started = false;
let timer: number | null = null;
let tick = 0;

const MUTE_KEY = "activity-muted";
const VOL_KEY = "activity-volume";
function userVol(): number {
  if (localStorage.getItem(MUTE_KEY) === "1") return 0;
  const v = parseInt(localStorage.getItem(VOL_KEY) ?? "100", 10);
  return Number.isFinite(v) ? Math.max(0, Math.min(200, v)) / 100 : 1;
}

// Target gains updated from the scene; the scheduler eases the buses toward them.
let gSlot = 0, gWheel = 0, gTable = 0, gMurmur = 0;

// Shared one-shot noise buffers for the roulette-tick / chip clicks. These fire
// several times a second near a busy table; allocating + filling a fresh buffer
// each time was needless GC churn, so we generate each once and reuse it (the
// per-hit gain envelope already shapes them, so identical samples are fine).
let rkBuf: AudioBuffer | null = null;
let chBuf: AudioBuffer | null = null;
function rkNoise(c: AudioContext): AudioBuffer {
  if (!rkBuf || rkBuf.sampleRate !== c.sampleRate) {
    const len = Math.floor(c.sampleRate * 0.02);
    rkBuf = c.createBuffer(1, len, c.sampleRate);
    const d = rkBuf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
  }
  return rkBuf;
}
function chNoise(c: AudioContext): AudioBuffer {
  if (!chBuf || chBuf.sampleRate !== c.sampleRate) {
    const len = Math.floor(c.sampleRate * 0.015);
    chBuf = c.createBuffer(1, len, c.sampleRate);
    const d = chBuf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / len);
  }
  return chBuf;
}

function makeNoiseLoop(c: AudioContext, seconds: number): AudioBuffer {
  const len = Math.floor(c.sampleRate * seconds);
  const buf = c.createBuffer(1, len, c.sampleRate);
  const d = buf.getChannelData(0);
  // Brownish noise — integrated white, gives a warm crowd-rumble rather than hiss.
  let last = 0;
  for (let i = 0; i < len; i++) {
    const w = Math.random() * 2 - 1;
    last = (last + 0.02 * w) / 1.02;
    d[i] = last * 2.4;
  }
  return buf;
}

function ensure(): AudioContext | null {
  if (!ctx) {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) return null;
    ctx = new Ctor();
    bed = ctx.createGain(); bed.gain.value = 1;
    const comp = ctx.createDynamicsCompressor();
    bed.connect(comp); comp.connect(ctx.destination);
    slotBus = ctx.createGain(); slotBus.gain.value = 0; slotBus.connect(bed);
    wheelBus = ctx.createGain(); wheelBus.gain.value = 0; wheelBus.connect(bed);
    tableBus = ctx.createGain(); tableBus.gain.value = 0; tableBus.connect(bed);
    // Continuous crowd murmur: looped brown noise through a band of vocal-ish
    // frequencies, very low gain, modulated by proximity to the gaming floor.
    murmurGain = ctx.createGain(); murmurGain.gain.value = 0;
    const lp = ctx.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 520;
    const hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 160;
    murmurSrc = ctx.createBufferSource();
    murmurSrc.buffer = makeNoiseLoop(ctx, 3); murmurSrc.loop = true;
    murmurSrc.connect(hp); hp.connect(lp); lp.connect(murmurGain); murmurGain.connect(bed);
    murmurSrc.start();
  }
  if (ctx.state === "suspended") void ctx.resume();
  return ctx;
}

// ── One-shot voices the scheduler fires into the per-layer buses ─────────────
function coin(t: number, g: number) {
  // Two quick bright sine pings = a slot "ching".
  for (const [i, f] of [988, 1319].entries()) {
    const o = ctx!.createOscillator(); o.type = "sine"; o.frequency.value = f;
    const ga = ctx!.createGain();
    ga.gain.setValueAtTime(0, t + i * 0.05);
    ga.gain.linearRampToValueAtTime(g, t + i * 0.05 + 0.005);
    ga.gain.exponentialRampToValueAtTime(0.0001, t + i * 0.05 + 0.18);
    o.connect(ga); ga.connect(slotBus!); o.start(t + i * 0.05); o.stop(t + i * 0.05 + 0.2);
    o.onended = () => { o.disconnect(); ga.disconnect(); };
  }
}
function slotArp(t: number, g: number) {
  // A cheerful little 3-note arpeggio (classic machine attract jingle).
  const notes = [523, 659, 784, 1047];
  notes.forEach((f, i) => {
    const o = ctx!.createOscillator(); o.type = "square"; o.frequency.value = f;
    const ga = ctx!.createGain();
    const tt = t + i * 0.07;
    ga.gain.setValueAtTime(g * 0.5, tt);
    ga.gain.exponentialRampToValueAtTime(0.0001, tt + 0.12);
    o.connect(ga); ga.connect(slotBus!); o.start(tt); o.stop(tt + 0.13);
    o.onended = () => { o.disconnect(); ga.disconnect(); };
  });
}
function rouletteTick(t: number, g: number) {
  // Short filtered-noise click — the ball skittering across the frets.
  const src = ctx!.createBufferSource(); src.buffer = rkNoise(ctx!);
  const bp = ctx!.createBiquadFilter(); bp.type = "bandpass"; bp.frequency.value = 2600; bp.Q.value = 2;
  const ga = ctx!.createGain();
  ga.gain.setValueAtTime(g, t);
  ga.gain.exponentialRampToValueAtTime(0.0001, t + 0.03);
  src.connect(bp); bp.connect(ga); ga.connect(wheelBus!); src.start(t); src.stop(t + 0.04);
  src.onended = () => { src.disconnect(); bp.disconnect(); ga.disconnect(); };
}
// ── Anime-style voices ───────────────────────────────────────────────────────
// The same three proximity layers, played by different instruments. A casino
// floor still sounds like a casino floor here — machines, a wheel, chips — but
// the machines chime on a koto rather than a square-wave arcade jingle, and the
// payout is a shrine bell. The layer structure and gains are untouched, so this
// is purely a change of timbre, not of mix.
//
// The "in" scale (D Eb G A Bb) — the semitone above the tonic is what makes a
// pentatonic run read as Japanese rather than as generic folk.
const IN_SCALE = [587.33, 622.25, 783.99, 880.0, 932.33];

function kotoPluck(t: number, g: number, f: number) {
  // Plucked string: a bright harmonic-rich tone decaying fast through a closing
  // lowpass, plus a tiny noise transient for the nail hitting the string.
  const o = ctx!.createOscillator(); o.type = "triangle"; o.frequency.value = f;
  const o2 = ctx!.createOscillator(); o2.type = "sawtooth"; o2.frequency.value = f * 2.006; // slight detune = shimmer
  const lp = ctx!.createBiquadFilter(); lp.type = "lowpass";
  lp.frequency.setValueAtTime(f * 6, t);
  lp.frequency.exponentialRampToValueAtTime(f * 1.2, t + 0.5);
  const ga = ctx!.createGain();
  ga.gain.setValueAtTime(0, t);
  ga.gain.linearRampToValueAtTime(g, t + 0.006);
  ga.gain.exponentialRampToValueAtTime(0.0001, t + 0.85);
  const g2 = ctx!.createGain(); g2.gain.value = 0.25;
  o.connect(lp); o2.connect(g2); g2.connect(lp); lp.connect(ga); ga.connect(slotBus!);
  o.start(t); o.stop(t + 0.9); o2.start(t); o2.stop(t + 0.9);
  o.onended = () => { o.disconnect(); o2.disconnect(); g2.disconnect(); lp.disconnect(); ga.disconnect(); };
}

function kotoRun(t: number, g: number) {
  // A short ascending figure up the scale — the attract phrase.
  const start = Math.floor(Math.random() * 2);
  for (let i = 0; i < 3; i++) kotoPluck(t + i * 0.11, g * 0.8, IN_SCALE[(start + i) % IN_SCALE.length]);
}

function suzuBell(t: number, g: number) {
  // Shrine bell: inharmonic partials (a bell's overtones are NOT integer
  // multiples — that inharmonicity is exactly what stops it sounding like a
  // flute) with a long tail.
  for (const [mult, amp] of [[1, 1], [2.76, 0.5], [5.4, 0.25]] as const) {
    const o = ctx!.createOscillator(); o.type = "sine"; o.frequency.value = 1174 * mult;
    const ga = ctx!.createGain();
    ga.gain.setValueAtTime(0, t);
    ga.gain.linearRampToValueAtTime(g * amp, t + 0.004);
    ga.gain.exponentialRampToValueAtTime(0.0001, t + 1.1 + amp * 0.6);
    o.connect(ga); ga.connect(slotBus!); o.start(t); o.stop(t + 1.8);
    o.onended = () => { o.disconnect(); ga.disconnect(); };
  }
}

function woodBlock(t: number, g: number) {
  // Hyoshigi — the hardwood clapper that stands in for the chip clack.
  const o = ctx!.createOscillator(); o.type = "triangle"; o.frequency.value = 1500;
  const bp = ctx!.createBiquadFilter(); bp.type = "bandpass"; bp.frequency.value = 1500; bp.Q.value = 6;
  const ga = ctx!.createGain();
  ga.gain.setValueAtTime(g, t);
  ga.gain.exponentialRampToValueAtTime(0.0001, t + 0.06);
  o.connect(bp); bp.connect(ga); ga.connect(tableBus!); o.start(t); o.stop(t + 0.07);
  o.onended = () => { o.disconnect(); bp.disconnect(); ga.disconnect(); };
}

function chip(t: number, g: number) {
  // Clay-chip clack: a couple of short mid clicks close together.
  const src = ctx!.createBufferSource(); src.buffer = chNoise(ctx!);
  const bp = ctx!.createBiquadFilter(); bp.type = "bandpass"; bp.frequency.value = 1200; bp.Q.value = 1.2;
  const ga = ctx!.createGain();
  ga.gain.setValueAtTime(g, t);
  ga.gain.exponentialRampToValueAtTime(0.0001, t + 0.025);
  src.connect(bp); bp.connect(ga); ga.connect(tableBus!); src.start(t); src.stop(t + 0.03);
  src.onended = () => { src.disconnect(); bp.disconnect(); ga.disconnect(); };
}

function scheduler() {
  if (!ctx || !bed) return;
  const now = ctx.currentTime;
  const v = userVol();
  // Ease the per-layer buses toward their proximity targets.
  slotBus!.gain.setTargetAtTime(gSlot * v, now, 0.15);
  wheelBus!.gain.setTargetAtTime(gWheel * v, now, 0.15);
  tableBus!.gain.setTargetAtTime(gTable * v, now, 0.15);
  murmurGain!.gain.setTargetAtTime(gMurmur * 0.07 * v, now, 0.3);

  // Fire sparse one-shots, weighted by how present each layer is. Randomized so
  // it never sounds like a metronome. Skip layers that are essentially silent.
  if (v > 0) {
    // The scheduler ticks ~9×/sec, so the trigger odds below are PER ~110ms.
    // In a dense machine bank each layer's gain pins near 1.0, so even small
    // odds add up fast (0.15 ⇒ ~1.4 events/sec/layer ⇒ a near-constant drone).
    // Keep these tiny so a ding/chime is occasional flavour: ~0.03 ⇒ roughly one
    // event every ~3–4s per layer, even standing right in the slots. Paired with
    // the ~75%-quieter gains so it reads as distant casino colour, not a metronome.
    // Which instruments play. The rates and gains are the SAME either way — only
    // the timbre changes — so anime mode can't accidentally end up louder or
    // busier than the tuning above, which took a pass of its own to get right.
    const anime = isAnime();
    if (gSlot > 0.05 && Math.random() < gSlot * 0.03) {
      if (anime) {
        if (Math.random() < 0.4) kotoRun(now + 0.02, 0.045); else suzuBell(now + 0.02, 0.04);
      } else if (Math.random() < 0.4) slotArp(now + 0.02, 0.045); else coin(now + 0.02, 0.055);
    }
    if (gWheel > 0.05 && Math.random() < gWheel * 0.035) {
      // A little burst of ball ticks accelerating then settling. A spinning
      // wheel sounds like a spinning wheel in any country, so this layer is
      // shared — inventing a "Japanese roulette" would be theming for its own
      // sake and would cost the one sound that tells you where the wheel is.
      const n = 3 + Math.floor(Math.random() * 4);
      for (let i = 0; i < n; i++) rouletteTick(now + 0.02 + i * (0.05 + i * 0.012), 0.04);
    }
    if (gTable > 0.05 && Math.random() < gTable * 0.03) {
      const n = 1 + Math.floor(Math.random() * 3);
      for (let i = 0; i < n; i++) (anime ? woodBlock : chip)(now + 0.02 + i * 0.04, 0.035);
    }
  }
  tick++;
}

/** Update the soundscape from the player's position: `near` carries the distance
 *  (world units) to the nearest slot / wheel / table on the current floor, and
 *  `murmurLevel` is the crowd-bed gain (0 = silent on the open decks, 1 = full out
 *  on the strip where it reads as city ambience, small = barely-there inside the
 *  enclosed casino where the constant rumble would otherwise just read as noise). */
export function updateCasinoAmbience(
  near: { slot: number; wheel: number; table: number },
  murmurLevel: number,
) {
  const RADIUS = 12; // you hear a machine type within ~12 units of the nearest one
  const fall = (d: number) => Math.max(0, Math.min(1, 1 - d / RADIUS));
  gSlot = fall(near.slot);
  gWheel = fall(near.wheel);
  gTable = fall(near.table);
  gMurmur = Math.max(0, Math.min(1, murmurLevel));
  // Don't spin up the audio engine until there's actually something to hear.
  if (!started && gSlot < 0.02 && gWheel < 0.02 && gTable < 0.02 && gMurmur < 0.02) return;
  const c = ensure();
  if (!c) return;
  if (!started) {
    started = true;
    timer = window.setInterval(scheduler, 110);
  }
}

export function stopCasinoAmbience() {
  if (timer !== null) { window.clearInterval(timer); timer = null; }
  started = false;
  gSlot = gWheel = gTable = gMurmur = 0;
  if (murmurSrc) { try { murmurSrc.stop(); } catch { /* already stopped */ } murmurSrc = null; }
  if (ctx) { void ctx.close(); ctx = null; bed = slotBus = wheelBus = tableBus = murmurGain = null; }
  rkBuf = chBuf = null;
}
