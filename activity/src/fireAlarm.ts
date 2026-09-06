// Synthesized fire-alarm horn in the ANSI Code-3 (Temporal-Three) pattern —
// three 0.5s honks separated by 0.5s gaps, then a 1.5s pause, repeating (a 4s
// cycle). Modeled on a typical electronic notifier horn (a harsh detuned tone
// through a band-pass), kept deliberately quiet. WebAudio only; respects mute/volume.

let ctx: AudioContext | null = null;
let master: GainNode | null = null;
let timer: number | null = null;
let cycleStart = 0;

const MASTER_LEVEL = 0.16; // toned-down overall level (restored on every start)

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
    master = ctx.createGain();
    master.gain.value = MASTER_LEVEL;
    const comp = ctx.createDynamicsCompressor();
    master.connect(comp);
    comp.connect(ctx.destination);
  }
  if (ctx.state === "suspended") void ctx.resume();
  return ctx;
}

/** One ~0.5s horn honk: a couple of detuned saws + an octave through a band-pass,
 *  with a sharp attack/decay so it reads as a hard electronic horn pulse. */
function honk(t: number, dur: number) {
  if (!ctx || !master) return;
  const bp = ctx.createBiquadFilter();
  bp.type = "bandpass"; bp.frequency.value = 1150; bp.Q.value = 0.9;
  const g = ctx.createGain();
  const peak = 0.5 * userVol();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(Math.max(0.0002, peak), t + 0.015);
  g.gain.setValueAtTime(Math.max(0.0002, peak), t + dur - 0.05);
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  bp.connect(g); g.connect(master);
  const oscs: OscillatorNode[] = [];
  for (const [type, freq, gain] of [["sawtooth", 440, 1], ["sawtooth", 442.5, 1], ["square", 880, 0.5]] as const) {
    const o = ctx.createOscillator();
    o.type = type; o.frequency.value = freq;
    const og = ctx.createGain(); og.gain.value = gain;
    o.connect(og); og.connect(bp);
    o.start(t); o.stop(t + dur);
    oscs.push(o);
  }
}

function scheduler() {
  if (!ctx) return;
  // Schedule whole Code-3 cycles a little ahead of the clock.
  while (cycleStart < ctx.currentTime + 0.6) {
    honk(cycleStart + 0.0, 0.5);
    honk(cycleStart + 1.0, 0.5);
    honk(cycleStart + 2.0, 0.5);
    cycleStart += 4.0; // 3 honks (0.5 on / 0.5 off) then a 1.5s pause
  }
}

export function startFireAlarm() {
  const c = ensure();
  if (!c) return;
  if (timer !== null) return; // already running
  // stopFireAlarm() hard-mutes the (persistent) master gain — restore it so a
  // second pull isn't silent. Without this only the first alarm ever sounds.
  if (master) master.gain.value = MASTER_LEVEL;
  cycleStart = c.currentTime + 0.05;
  scheduler();
  timer = window.setInterval(scheduler, 200);
}

export function stopFireAlarm() {
  if (timer !== null) { window.clearInterval(timer); timer = null; }
  if (master) master.gain.value = 0;
}
