// Asset-free footstep SFX for the Casino Experience, synthesized with WebAudio
// (same approach + mute/volume contract as ../../clubAudio). Each step is a short
// shaped noise burst, voiced per surface so carpet thuds softly, tile clicks
// bright, wood knocks woody, metal rings, and stone slaps flat. Triggered from
// scene.ts on each foot-plant of the walk cycle.

export type Surface = "carpet" | "tile" | "wood" | "metal" | "stone";

let ctx: AudioContext | null = null;
let bus: GainNode | null = null;
// One shared white-noise buffer, reused by every footstep. The per-step pitch /
// level jitter is what keeps consecutive steps from sounding cloned, so there's
// no need to allocate + fill a fresh noise buffer on each plant (that allocation
// ran several times a second while walking and was the worst GC offender here).
let noiseBuf: AudioBuffer | null = null;
function noise(c: AudioContext): AudioBuffer {
  if (!noiseBuf || noiseBuf.sampleRate !== c.sampleRate) {
    const len = Math.floor(c.sampleRate * 0.2); // longer than the longest footstep decay
    noiseBuf = c.createBuffer(1, len, c.sampleRate);
    const d = noiseBuf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
  }
  return noiseBuf;
}

const MUTE_KEY = "activity-muted";
const VOL_KEY = "activity-volume";
function userVol(): number {
  if (localStorage.getItem(MUTE_KEY) === "1") return 0;
  const v = parseInt(localStorage.getItem(VOL_KEY) ?? "100", 10);
  return Number.isFinite(v) ? Math.max(0, Math.min(200, v)) / 100 : 1;
}

function ensure(): AudioContext | null {
  if (!ctx) {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) return null;
    ctx = new Ctor();
    bus = ctx.createGain();
    bus.gain.value = 1;
    const comp = ctx.createDynamicsCompressor();
    bus.connect(comp);
    comp.connect(ctx.destination);
  }
  if (ctx.state === "suspended") void ctx.resume();
  return ctx;
}

// Per-surface voicing: filter type/cutoff, envelope length, base level, and an
// optional resonant body tone (a quick pitched sine that gives wood/metal mass).
interface Voice {
  filter: BiquadFilterType;
  cutoff: number;
  q: number;
  decay: number;
  level: number;
  body?: { freq: number; decay: number; level: number; type: OscillatorType };
}
const VOICES: Record<Surface, Voice> = {
  carpet: { filter: "lowpass", cutoff: 620, q: 0.6, decay: 0.085, level: 0.10 },
  tile:   { filter: "bandpass", cutoff: 3200, q: 1.4, decay: 0.055, level: 0.16,
            body: { freq: 1800, decay: 0.04, level: 0.05, type: "sine" } },
  wood:   { filter: "lowpass", cutoff: 1400, q: 0.8, decay: 0.075, level: 0.14,
            body: { freq: 130, decay: 0.09, level: 0.10, type: "sine" } },
  metal:  { filter: "highpass", cutoff: 2200, q: 0.7, decay: 0.07, level: 0.12,
            body: { freq: 2600, decay: 0.12, level: 0.05, type: "triangle" } },
  stone:  { filter: "lowpass", cutoff: 950, q: 0.7, decay: 0.06, level: 0.13 },
};

/** Play one footstep on the given surface. `gain` (0..1) scales with stride speed
 *  so sprinting lands harder than a slow walk. No-op while muted / before audio
 *  is unlocked by a user gesture. */
export function playFootstep(surface: Surface, gain = 1) {
  const vol = userVol();
  if (vol <= 0) return;
  const c = ensure();
  if (!c || !bus) return;
  const v = VOICES[surface];
  const t = c.currentTime;
  // Slight random pitch/level jitter so consecutive steps don't sound cloned.
  const jitter = 0.85 + Math.random() * 0.3;
  const lvl = v.level * gain * vol * jitter;

  // Shaped noise burst (the "scuff") — plays a slice of the shared noise buffer.
  const src = c.createBufferSource(); src.buffer = noise(c);
  const flt = c.createBiquadFilter();
  flt.type = v.filter; flt.frequency.value = v.cutoff * jitter; flt.Q.value = v.q;
  const ga = c.createGain();
  ga.gain.setValueAtTime(lvl, t);
  ga.gain.exponentialRampToValueAtTime(0.0001, t + v.decay);
  src.connect(flt); flt.connect(ga); ga.connect(bus);
  src.start(t); src.stop(t + v.decay + 0.02);
  // Drop the nodes out of the graph once they finish so they don't pile up.
  src.onended = () => { src.disconnect(); flt.disconnect(); ga.disconnect(); };

  // Optional resonant body tone (gives wood/metal/tile their material).
  if (v.body) {
    const o = c.createOscillator(); o.type = v.body.type;
    o.frequency.setValueAtTime(v.body.freq * jitter, t);
    const og = c.createGain();
    og.gain.setValueAtTime(v.body.level * gain * vol * jitter, t);
    og.gain.exponentialRampToValueAtTime(0.0001, t + v.body.decay);
    o.connect(og); og.connect(bus); o.start(t); o.stop(t + v.body.decay + 0.02);
    o.onended = () => { o.disconnect(); og.disconnect(); };
  }
}

/** Release the footstep audio graph (called when the experience unmounts). */
export function stopFootstepAudio() {
  if (ctx) { void ctx.close(); ctx = null; bus = null; noiseBuf = null; }
}
