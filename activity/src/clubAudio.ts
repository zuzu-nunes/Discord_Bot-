// Synthesized positional club music for the dance-club annex. A looping
// 4-on-the-floor groove (kick + offbeat hats + filtered bass) whose volume
// scales with how close the player is to a club stage — louder as you approach,
// silent across the casino. WebAudio only (no assets); respects global mute/volume.

let ctx: AudioContext | null = null;
let bus: GainNode | null = null;   // distance/intensity gain
let started = false;
let schedTimer: number | null = null;
let nextNoteTime = 0;
let step = 0;
let bpm = 124;
let targetGain = 0;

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
    bus.gain.value = 0;
    const comp = ctx.createDynamicsCompressor();
    bus.connect(comp);
    comp.connect(ctx.destination);
  }
  if (ctx.state === "suspended") void ctx.resume();
  return ctx;
}

function kick(t: number, g: number) {
  const o = ctx!.createOscillator(), ga = ctx!.createGain();
  o.frequency.setValueAtTime(150, t);
  o.frequency.exponentialRampToValueAtTime(45, t + 0.12);
  ga.gain.setValueAtTime(g, t);
  ga.gain.exponentialRampToValueAtTime(0.001, t + 0.18);
  o.connect(ga); ga.connect(bus!); o.start(t); o.stop(t + 0.2);
}
function hat(t: number, g: number) {
  const len = Math.floor(ctx!.sampleRate * 0.05);
  const buf = ctx!.createBuffer(1, len, ctx!.sampleRate);
  const d = buf.getChannelData(0);
  for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
  const src = ctx!.createBufferSource(); src.buffer = buf;
  const hp = ctx!.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 7000;
  const ga = ctx!.createGain();
  ga.gain.setValueAtTime(g, t);
  ga.gain.exponentialRampToValueAtTime(0.001, t + 0.04);
  src.connect(hp); hp.connect(ga); ga.connect(bus!); src.start(t); src.stop(t + 0.05);
}
function bass(t: number, freq: number, g: number) {
  const o = ctx!.createOscillator(); o.type = "sawtooth"; o.frequency.value = freq;
  const lp = ctx!.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 520;
  const ga = ctx!.createGain();
  ga.gain.setValueAtTime(g, t);
  ga.gain.exponentialRampToValueAtTime(0.001, t + 0.22);
  o.connect(lp); lp.connect(ga); ga.connect(bus!); o.start(t); o.stop(t + 0.25);
}

const BASS_PAT = [55, 0, 0, 0, 55, 0, 82, 0, 55, 0, 0, 0, 73, 0, 82, 0];
function scheduler() {
  if (!ctx || !bus) return;
  const sixteenth = (60 / bpm) / 4;
  while (nextNoteTime < ctx.currentTime + 0.12) {
    const s = step % 16;
    if (s % 4 === 0) kick(nextNoteTime, 0.9);
    if (s % 2 === 1) hat(nextNoteTime, 0.22);
    if (BASS_PAT[s]) bass(nextNoteTime, BASS_PAT[s], 0.45);
    nextNoteTime += sixteenth;
    step++;
  }
  bus.gain.setTargetAtTime(targetGain * userVol(), ctx.currentTime, 0.1);
}

/** Set how loud the club beat is (0 = silent/far, 1 = on the dance floor) and
 *  which level's groove to play (varies the tempo a touch per floor). */
export function setClubIntensity(intensity: number, floor = 0) {
  targetGain = Math.max(0, Math.min(1, intensity)) * 0.45; // master cap
  bpm = 120 + floor * 4;
  if (intensity <= 0.001 && !started) return; // don't spin up the engine until near
  const c = ensure();
  if (!c || !bus) return;
  if (!started) {
    started = true;
    nextNoteTime = c.currentTime + 0.1;
    schedTimer = window.setInterval(scheduler, 25);
  }
}

export function stopClubAudio() {
  if (schedTimer !== null) { window.clearInterval(schedTimer); schedTimer = null; }
  started = false;
  targetGain = 0;
  if (bus) bus.gain.value = 0;
  if (ctx) { void ctx.close(); ctx = null; bus = null; }
}
