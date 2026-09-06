// Synthesized go-kart audio — no assets, everything built from oscillators and
// noise at runtime.
//
// The engine is three detuned voices (sub sine, saw pair, square bite) through
// a lowpass whose cutoff tracks throttle, so lifting off darkens the note the
// way a real engine does instead of merely getting quieter. On top of that:
// a rev-limiter flutter at the speed ceiling, a backfire crack when you lift at
// high revs, tyre scrub that follows ACTUAL lateral slip rather than a drift
// flag, and a rail-scrape layer.
//
// Everything lands in a convolution reverb built from a synthesized impulse, so
// the whole thing sits in a big concrete barn rather than in your head. That
// single detail does more for "indoor karting" than any amount of engine
// modelling — the old dry mix sounded like a wasp in a jar.
//
// Rivals get a cheap second engine voice each, panned and attenuated by their
// offset from the listener, so a pack race has traffic around you.
//
// Lazily creates its own AudioContext on first mount (a user gesture — the E
// press — always precedes it, so autoplay policy is satisfied).

let ctx: AudioContext | null = null;
let master: GainNode | null = null;
let dry: GainNode | null = null;
let wet: GainNode | null = null;
let engGain: GainNode | null = null;
let subOsc: OscillatorNode | null = null;
let osc1: OscillatorNode | null = null;
let osc2: OscillatorNode | null = null;
let biteOsc: OscillatorNode | null = null;
let biteGain: GainNode | null = null;
let filt: BiquadFilterNode | null = null;
let scrubGain: GainNode | null = null;
let scrubBp: BiquadFilterNode | null = null;
let scrapeGain: GainNode | null = null;
let noiseBuf: AudioBuffer | null = null;
let running = false;
let lastSpeed = 0;
let nextBackfireOk = 0;

/** A decaying-noise impulse response: the kart hall, roughly. Stereo, with the
 *  channels decorrelated so it opens up rather than collapsing to the centre. */
function makeHallImpulse(c: AudioContext): AudioBuffer {
  const dur = 1.9, n = Math.floor(c.sampleRate * dur);
  const buf = c.createBuffer(2, n, c.sampleRate);
  for (let ch = 0; ch < 2; ch++) {
    const d = buf.getChannelData(ch);
    for (let i = 0; i < n; i++) {
      const t = i / n;
      // Exponential tail, plus a slow build so it reads as a large room rather
      // than a plate. Sparse early reflections give it walls.
      const decay = Math.pow(1 - t, 2.6);
      let v = (Math.random() * 2 - 1) * decay;
      if (i < c.sampleRate * 0.09 && Math.random() < 0.0016) v += (Math.random() * 2 - 1) * 0.7;
      d[i] = v;
    }
  }
  return buf;
}

function whiteNoise(c: AudioContext): AudioBuffer {
  if (noiseBuf) return noiseBuf;
  const len = c.sampleRate;
  const buf = c.createBuffer(1, len, c.sampleRate);
  const d = buf.getChannelData(0);
  for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
  noiseBuf = buf;
  return buf;
}

function loopNoise(c: AudioContext, dest: AudioNode): void {
  const src = c.createBufferSource();
  src.buffer = whiteNoise(c);
  src.loop = true;
  src.connect(dest);
  src.start();
}

function ensureGraph(): boolean {
  try {
    ctx = ctx || new (window.AudioContext
      || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)();
    if (ctx.state === "suspended") void ctx.resume();
    if (master) return true;
    const c = ctx;

    master = c.createGain(); master.gain.value = 0; master.connect(c.destination);
    // Parallel dry/wet so the reverb can be generous without smearing the
    // engine's attack into mush.
    dry = c.createGain(); dry.gain.value = 0.78; dry.connect(master);
    const conv = c.createConvolver(); conv.buffer = makeHallImpulse(c);
    wet = c.createGain(); wet.gain.value = 0.34; wet.connect(master);
    conv.connect(wet);
    const bus = c.createGain(); bus.gain.value = 1; bus.connect(dry); bus.connect(conv);

    // ── Engine ──
    filt = c.createBiquadFilter(); filt.type = "lowpass"; filt.frequency.value = 420; filt.Q.value = 1.4;
    engGain = c.createGain(); engGain.gain.value = 0;
    subOsc = c.createOscillator(); subOsc.type = "sine"; subOsc.frequency.value = 27;
    osc1 = c.createOscillator(); osc1.type = "sawtooth"; osc1.frequency.value = 55;
    osc2 = c.createOscillator(); osc2.type = "sawtooth"; osc2.frequency.value = 55; osc2.detune.value = 16;
    // The bite voice is gated by throttle — it is what makes on-power different
    // from coasting at the same speed.
    biteOsc = c.createOscillator(); biteOsc.type = "square"; biteOsc.frequency.value = 110;
    biteGain = c.createGain(); biteGain.gain.value = 0;
    biteOsc.connect(biteGain); biteGain.connect(filt);
    subOsc.connect(filt); osc1.connect(filt); osc2.connect(filt);
    filt.connect(engGain); engGain.connect(bus);
    subOsc.start(); osc1.start(); osc2.start(); biteOsc.start();

    // ── Tyre scrub (continuous, follows real lateral slip) ──
    scrubBp = c.createBiquadFilter(); scrubBp.type = "bandpass";
    scrubBp.frequency.value = 900; scrubBp.Q.value = 3.0;
    scrubGain = c.createGain(); scrubGain.gain.value = 0;
    scrubBp.connect(scrubGain); scrubGain.connect(bus);
    loopNoise(c, scrubBp);

    // ── Rail scrape (harsher, higher, only while pinned) ──
    const scrapeBp = c.createBiquadFilter(); scrapeBp.type = "bandpass";
    scrapeBp.frequency.value = 2600; scrapeBp.Q.value = 1.2;
    scrapeGain = c.createGain(); scrapeGain.gain.value = 0;
    scrapeBp.connect(scrapeGain); scrapeGain.connect(bus);
    loopNoise(c, scrapeBp);

    return true;
  } catch {
    return false; // audio blocked/unavailable — karting stays silent, no throw
  }
}

/** Fade the engine in (call on kart mount). */
export function startKartAudio(): void {
  if (!ensureGraph() || !ctx || !master) return;
  running = true;
  lastSpeed = 0;
  master.gain.cancelScheduledValues(ctx.currentTime);
  master.gain.setTargetAtTime(1.0, ctx.currentTime, 0.12);
}

/** A short cracking pop — the overrun backfire when you lift at high revs. */
function backfire(c: AudioContext, dest: AudioNode, t: number): void {
  const src = c.createBufferSource();
  src.buffer = whiteNoise(c);
  const bp = c.createBiquadFilter(); bp.type = "bandpass";
  bp.frequency.value = 320 + Math.random() * 180; bp.Q.value = 1.6;
  const g = c.createGain();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(0.16, t + 0.006);
  g.gain.exponentialRampToValueAtTime(0.0001, t + 0.13);
  src.connect(bp); bp.connect(g); g.connect(dest);
  src.start(t); src.stop(t + 0.2);
}

export interface KartAudioState {
  speedFrac: number;   // |speed| / max, 0..1
  throttle: number;    // +1 on power, -1 braking, 0 coasting
  latSlip: number;     // lateral slip in u/s
  drifting: boolean;
  railHit: boolean;
  onLimiter: boolean;
}

/** Per-frame engine state. */
export function updateKartAudio(st: KartAudioState): void {
  if (!running || !ctx || !osc1 || !osc2 || !subOsc || !biteOsc || !biteGain
    || !filt || !engGain || !scrubGain || !scrubBp || !scrapeGain) return;
  const t = ctx.currentTime;
  const s = Math.min(1, Math.max(0, st.speedFrac));

  // Quadratic pitch curve reads as gears winding out; idle putters at ~55 Hz.
  // The limiter adds a fast flutter instead of a flat ceiling, so pinning the
  // throttle at top speed sounds like the engine is being held back.
  const flutter = st.onLimiter ? Math.sin(t * 92) * 7 : 0;
  const f = 55 + 165 * s * s + 25 * s + flutter;
  subOsc.frequency.setTargetAtTime(f * 0.5, t, 0.06);
  osc1.frequency.setTargetAtTime(f, t, 0.06);
  osc2.frequency.setTargetAtTime(f, t, 0.06);
  biteOsc.frequency.setTargetAtTime(f * 2, t, 0.06);

  // Throttle shapes timbre, not just level: on power is bright and has the
  // square voice, off power is dark and thin.
  const onPower = st.throttle > 0 ? 1 : 0;
  filt.frequency.setTargetAtTime(300 + 900 * s + 700 * onPower, t, 0.07);
  biteGain.gain.setTargetAtTime(0.016 * onPower * (0.3 + 0.7 * s), t, 0.09);
  engGain.gain.setTargetAtTime(0.026 + 0.05 * s, t, 0.08);

  // Backfire on a hard lift at speed, rate-limited so it stays an accent.
  if (st.throttle <= 0 && lastSpeed > 0.55 && s > 0.5 && t > nextBackfireOk && dry) {
    nextBackfireOk = t + 0.45 + Math.random() * 0.7;
    backfire(ctx, dry, t + 0.02);
  }
  lastSpeed = s;

  // Tyre scrub scales with real slip, so a scruffy line hisses a little and a
  // full drift howls — the old binary drift flag jumped straight to howling.
  const slip = Math.min(1, st.latSlip / 7);
  const squeal = st.drifting ? 1 : 0.45;
  scrubGain.gain.setTargetAtTime(0.055 * slip * squeal, t, slip > 0.05 ? 0.05 : 0.16);
  scrubBp.frequency.setTargetAtTime(760 + 640 * slip, t, 0.08);

  scrapeGain.gain.setTargetAtTime(st.railHit ? 0.03 * (0.25 + 0.75 * s) : 0, t, st.railHit ? 0.02 : 0.1);
}

// ── Rival karts ──────────────────────────────────────────────────────────────
interface Rival { osc: OscillatorNode; gain: GainNode; pan: StereoPannerNode }
const rivals: Rival[] = [];

/** Engine drone for nearby rival karts, positioned relative to the listener.
 *  `rel` entries are (right, forward, speedFrac) in listener space. Voices are
 *  pooled and reused; extra rivals beyond the pool are simply not voiced. */
export function updateKartRivals(rel: { right: number; fwd: number; speedFrac: number }[]): void {
  if (!running || !ctx || !master) return;
  const c = ctx, t = c.currentTime;
  const MAX_VOICES = 5;
  const near = rel
    .map((r) => ({ ...r, d: Math.hypot(r.right, r.fwd) }))
    .filter((r) => r.d < 42)
    .sort((a, b) => a.d - b.d)
    .slice(0, MAX_VOICES);

  while (rivals.length < near.length && rivals.length < MAX_VOICES) {
    const osc = c.createOscillator(); osc.type = "sawtooth"; osc.frequency.value = 80;
    const lp = c.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 700;
    const gain = c.createGain(); gain.gain.value = 0;
    const pan = c.createStereoPanner();
    osc.connect(lp); lp.connect(gain); gain.connect(pan); pan.connect(master);
    osc.start();
    rivals.push({ osc, gain, pan });
  }
  for (let i = 0; i < rivals.length; i++) {
    const v = rivals[i], r = near[i];
    if (!r) { v.gain.gain.setTargetAtTime(0, t, 0.15); continue; }
    // Inverse-ish falloff, and pan by the lateral component.
    const att = Math.max(0, 1 - r.d / 42);
    v.gain.gain.setTargetAtTime(0.05 * att * att * (0.35 + 0.65 * r.speedFrac), t, 0.08);
    v.osc.frequency.setTargetAtTime(55 + 150 * r.speedFrac * r.speedFrac, t, 0.09);
    v.pan.pan.setTargetAtTime(Math.max(-1, Math.min(1, r.right / Math.max(6, r.d))), t, 0.1);
  }
}

/** Fade out (dismount / scene teardown). The graph stays for the next ride. */
export function stopKartAudio(): void {
  running = false;
  if (!ctx || !master) return;
  master.gain.cancelScheduledValues(ctx.currentTime);
  master.gain.setTargetAtTime(0.0, ctx.currentTime, 0.1);
  for (const v of rivals) v.gain.gain.setTargetAtTime(0, ctx.currentTime, 0.1);
}
