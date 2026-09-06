// Global sound engine — every effect is synthesized with WebAudio (oscillators
// + a shared noise buffer), so no audio assets need to load through Discord's
// activity proxy. Volumes are deliberately subtle: casino ambience, not a
// slot-machine assault.
//
// Usage: playSound("chip") from anywhere. Mute state is global, persisted in
// localStorage, and toggled by the 🔊 button next to the theme picker
// (components/SoundButton.tsx). A muted engine never even creates the
// AudioContext.

export type SoundName =
  | "click"   // generic UI tap (auto-played for every <button>)
  | "tick"    // tiny blip — reel ticks, countdowns
  | "deal"    // card swish
  | "flip"    // coin / card flip ping
  | "chip"    // chip clack — placing a bet
  | "win"     // short ascending arpeggio
  | "bigwin"  // longer fanfare
  | "lose"    // descending womp
  | "alarm"   // fire-alarm horn burst (looped by the caller while active)
  | "fart"    // 💨 the stall
  | "flush"   // toilet flush swirl
  | "water"   // ~2.5s running tap
  | "dryer"   // ~2.5s hand-dryer blast
  | "crumple" // scrunching a paper towel
  | "whoosh"  // tossing it
  | "swish"   // it drops cleanly in the bin
  | "clank";  // it misses / hits the rim

const MUTE_KEY = "activity-muted";
const VOL_KEY = "activity-volume";

// User volume is 0-200%; 100% maps to this master gain. A compressor sits
// between the master and the destination so 200% gets loud, not clippy.
const GAIN_AT_100 = 0.75;

let muted = localStorage.getItem(MUTE_KEY) === "1";
let volume = (() => {
  const v = parseInt(localStorage.getItem(VOL_KEY) ?? "100", 10);
  return Number.isFinite(v) ? Math.max(0, Math.min(200, v)) : 100;
})();
let actx: AudioContext | null = null;
let master: GainNode | null = null;
let noiseBuf: AudioBuffer | null = null;
let lastClickAt = 0;

function masterGain(): number {
  return GAIN_AT_100 * (volume / 100);
}

function ensureCtx(): AudioContext | null {
  if (muted || volume === 0) return null;
  if (!actx) {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) return null;
    actx = new Ctor();
    master = actx.createGain();
    master.gain.value = masterGain();
    const comp = actx.createDynamicsCompressor();
    master.connect(comp);
    comp.connect(actx.destination);
  }
  if (actx.state === "suspended") void actx.resume();
  return actx;
}

function noise(ctx: AudioContext): AudioBuffer {
  if (!noiseBuf || noiseBuf.sampleRate !== ctx.sampleRate) {
    noiseBuf = ctx.createBuffer(1, ctx.sampleRate * 0.5, ctx.sampleRate);
    const d = noiseBuf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  }
  return noiseBuf;
}

/** One enveloped oscillator note. Frequencies in Hz, times in seconds from now. */
function tone(
  type: OscillatorType, f0: number, f1: number,
  start: number, dur: number, peak: number,
) {
  if (!actx || !master) return;
  const t0 = actx.currentTime + start;
  const osc = actx.createOscillator();
  const g = actx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(f0, t0);
  if (f1 !== f0) osc.frequency.exponentialRampToValueAtTime(Math.max(1, f1), t0 + dur);
  g.gain.setValueAtTime(0.0001, t0);
  g.gain.exponentialRampToValueAtTime(peak, t0 + 0.008);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
  osc.connect(g).connect(master);
  osc.start(t0);
  osc.stop(t0 + dur + 0.02);
}

/** tone(), but pushed through a gentle low-pass so the harmonics that make a
    raw oscillator sound cheap and buzzy are rolled off. Use this wherever a
    note should read as "an instrument in a room" rather than "a beeper". */
function softTone(
  type: OscillatorType, f0: number, f1: number,
  start: number, dur: number, peak: number,
  cutoff: number, q = 0.6,
) {
  if (!actx || !master) return;
  const t0 = actx.currentTime + start;
  const osc = actx.createOscillator();
  const lp = actx.createBiquadFilter();
  const g = actx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(f0, t0);
  if (f1 !== f0) osc.frequency.exponentialRampToValueAtTime(Math.max(1, f1), t0 + dur);
  lp.type = "lowpass";
  lp.Q.value = q;
  // Sweep the cutoff down with the note so the tail darkens as it fades — the
  // single biggest difference between a synthy blip and a struck/plucked body.
  lp.frequency.setValueAtTime(cutoff, t0);
  lp.frequency.exponentialRampToValueAtTime(Math.max(120, cutoff * 0.35), t0 + dur);
  // Slightly slower attack than tone()'s 8ms click, for the same reason.
  g.gain.setValueAtTime(0.0001, t0);
  g.gain.exponentialRampToValueAtTime(peak, t0 + 0.022);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
  osc.connect(lp).connect(g).connect(master);
  osc.start(t0);
  osc.stop(t0 + dur + 0.02);
}

/** Enveloped band-passed noise burst (chip clacks, card swishes). */
function hiss(
  start: number, dur: number, peak: number,
  filterFrom: number, filterTo: number, q = 1,
) {
  if (!actx || !master) return;
  const t0 = actx.currentTime + start;
  const src = actx.createBufferSource();
  src.buffer = noise(actx);
  const bp = actx.createBiquadFilter();
  bp.type = "bandpass";
  bp.Q.value = q;
  bp.frequency.setValueAtTime(filterFrom, t0);
  if (filterTo !== filterFrom) bp.frequency.exponentialRampToValueAtTime(filterTo, t0 + dur);
  const g = actx.createGain();
  g.gain.setValueAtTime(0.0001, t0);
  g.gain.exponentialRampToValueAtTime(peak, t0 + 0.006);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
  src.connect(bp).connect(g).connect(master);
  src.start(t0, Math.random() * 0.3, dur + 0.05);
}

const RECIPES: Record<SoundName, () => void> = {
  click: () => tone("square", 950, 500, 0, 0.035, 0.05),
  tick: () => tone("square", 1600, 1400, 0, 0.02, 0.04),
  deal: () => {
    hiss(0, 0.09, 0.16, 900, 3200, 0.8);
    tone("triangle", 320, 240, 0.05, 0.05, 0.05);
  },
  flip: () => {
    tone("sine", 900, 1500, 0, 0.18, 0.12);
    tone("sine", 1800, 2600, 0.02, 0.12, 0.05);
  },
  chip: () => {
    hiss(0, 0.035, 0.28, 2400, 1800, 2.5);
    hiss(0.045, 0.03, 0.18, 3000, 2200, 2.5);
    tone("triangle", 520, 480, 0, 0.04, 0.07);
  },
  win: () => {
    tone("triangle", 523.25, 523.25, 0, 0.14, 0.16);   // C5
    tone("triangle", 659.25, 659.25, 0.09, 0.14, 0.16); // E5
    tone("triangle", 783.99, 783.99, 0.18, 0.22, 0.16); // G5
  },
  bigwin: () => {
    const seq = [523.25, 659.25, 783.99, 1046.5, 1318.5]; // C5 E5 G5 C6 E6
    seq.forEach((f, i) => tone("triangle", f, f, i * 0.085, 0.16, 0.15));
    // closing chord
    [523.25, 783.99, 1046.5].forEach((f) => tone("triangle", f, f, 0.46, 0.5, 0.1));
    hiss(0.46, 0.4, 0.06, 4000, 8000, 0.6); // sparkle
  },
  // "Not this time." A soft felt thud as the hand is swept, then a gentle
  // minor-third fall (G4 → E♭4) on low-passed triangles over an E♭2 body.
  // Deliberately quiet, dark and short: the two detuned sawtooths this used to
  // be swooped like a cartoon womp, which is the one sound in a casino that
  // never actually happens.
  lose: () => {
    hiss(0, 0.085, 0.045, 320, 150, 0.7);            // cards/chips pushed away
    softTone("sine", 210, 130, 0, 0.14, 0.075, 480); // its body
    softTone("triangle", 392.0, 392.0, 0.05, 0.26, 0.07, 1500);   // G4
    softTone("triangle", 311.13, 311.13, 0.19, 0.5, 0.065, 1150); // E♭4
    softTone("sine", 77.78, 77.78, 0.19, 0.62, 0.05, 400);        // E♭2 under it
  },
  // A fire-alarm horn: two harsh square-wave blasts (hi/lo) per call. The caller
  // loops it (~every 0.8s) for the duration of the alarm.
  alarm: () => {
    tone("square", 880, 880, 0, 0.34, 0.13);
    tone("square", 660, 660, 0.4, 0.34, 0.13);
  },
  // 💨 A low sputtering brap: a wobbling sawtooth + a little noise body. Two of
  // them, the second shorter, because one is never enough.
  fart: () => {
    tone("sawtooth", 130, 70, 0, 0.45, 0.16);
    tone("sawtooth", 95, 60, 0.02, 0.45, 0.10);
    hiss(0, 0.45, 0.05, 180, 360, 1.2);
    tone("sawtooth", 150, 80, 0.6, 0.3, 0.12);
    hiss(0.6, 0.3, 0.04, 220, 380, 1.2);
  },
  // Toilet flush: a descending swirl of water noise.
  flush: () => {
    hiss(0, 1.3, 0.12, 800, 300, 0.5);
    hiss(0.2, 1.1, 0.07, 2000, 600, 0.8);
  },
  // Running tap: steady mid band-passed noise for ~2.5s with a tiny splash top.
  water: () => {
    hiss(0, 2.5, 0.09, 1100, 1500, 0.6);
    hiss(0, 2.5, 0.04, 3000, 3600, 0.9);
  },
  // Hand dryer: a low motor whoosh + hum sustained for ~2.5s.
  dryer: () => {
    hiss(0, 2.5, 0.16, 320, 520, 0.4);
    tone("sawtooth", 105, 120, 0, 2.5, 0.05);
    tone("sawtooth", 210, 230, 0, 2.5, 0.03);
  },
  // Scrunching paper: two quick crinkly noise bursts.
  crumple: () => {
    hiss(0, 0.12, 0.10, 2000, 4500, 0.9);
    hiss(0.08, 0.14, 0.08, 2600, 3800, 1.1);
  },
  // Underhand toss: a soft rising air whoosh.
  whoosh: () => {
    hiss(0, 0.22, 0.07, 600, 2200, 0.7);
  },
  // Clean swish into the bin: a satisfying little two-note ding.
  swish: () => {
    tone("sine", 784, 784, 0, 0.12, 0.12);
    tone("sine", 1175, 1175, 0.08, 0.18, 0.12);
  },
  // Miss / rim: a dull metallic clank.
  clank: () => {
    tone("triangle", 240, 150, 0, 0.18, 0.12);
    hiss(0, 0.1, 0.05, 1200, 800, 1.5);
  },
};

export function playSound(name: SoundName): void {
  if (muted || volume === 0) return;
  try {
    if (!ensureCtx()) return;
    RECIPES[name]();
  } catch {
    /* never let audio break gameplay */
  }
}

export function getVolume(): number {
  return volume;
}

/** 0-200 (%). Applied live to the master gain and persisted. */
export function setVolume(v: number): void {
  volume = Math.max(0, Math.min(200, Math.round(v)));
  localStorage.setItem(VOL_KEY, String(volume));
  if (master) master.gain.value = masterGain();
}

const lastPlayed: Partial<Record<SoundName, number>> = {};

/** playSound, but at most once per `ms` for that sound — for events that can
    fire in bursts (a whole row of cards mounting at once). */
export function playSoundThrottled(name: SoundName, ms = 90): void {
  const now = performance.now();
  if (now - (lastPlayed[name] ?? -Infinity) < ms) return;
  lastPlayed[name] = now;
  playSound(name);
}

export function isMuted(): boolean {
  return muted;
}

export function setMuted(m: boolean): void {
  muted = m;
  localStorage.setItem(MUTE_KEY, m ? "1" : "0");
}

/** Subtle tap for every real button press, app-wide. Installed once from App.
    Capture phase so it fires even when handlers stopPropagation. Idempotent and
    returns a remover, so a StrictMode double-mount (or any App remount) can't
    leave a second listener firing the click on every press. */
let clickSoundHandler: ((e: Event) => void) | null = null;
export function installGlobalClickSound(): () => void {
  if (clickSoundHandler) return () => {}; // already installed — no duplicate
  const handler = (e: Event) => {
    if (muted) return;
    const t = (e as PointerEvent).target;
    if (!(t instanceof Element) || !t.closest("button")) return;
    const now = performance.now();
    if (now - lastClickAt < 60) return; // de-dupe rapid double events
    lastClickAt = now;
    playSound("click");
  };
  clickSoundHandler = handler;
  document.addEventListener("pointerdown", handler, { capture: true, passive: true });
  return () => {
    document.removeEventListener("pointerdown", handler, { capture: true });
    if (clickSoundHandler === handler) clickSoundHandler = null;
  };
}
