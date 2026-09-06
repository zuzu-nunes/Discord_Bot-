// Zone-based fire-alarm audio. The main casino runs a Wheelock voice-evac system, so
// it plays the Notifier UCLA voice-evac message; the strip buildings run horn/strobes,
// so they play the System Sensor SpectrAlert horn. Both loop via an HTML Audio element
// and are kept WELL below a real alarm's level (it's a game, not a life-safety system).
// Respects the global mute/volume.
const MUTE_KEY = "activity-muted";
const VOL_KEY = "activity-volume";
function userVol(): number {
  if (localStorage.getItem(MUTE_KEY) === "1") return 0;
  const v = parseInt(localStorage.getItem(VOL_KEY) ?? "100", 10);
  return Number.isFinite(v) ? Math.max(0, Math.min(200, v)) / 100 : 1;
}

let cur: HTMLAudioElement | null = null;
let baseVol = 0;   // per-track base level (voice vs horn)
let prox = 1;      // proximity gain 0..1, driven by the scene each frame

function applyVol(): void { if (cur) cur.volume = Math.min(1, baseVol * prox * userVol()); }

/** Start the alarm sound for the building that was pulled. zone === "casino" → voice
 *  evac; anything else (strip building) → SpectrAlert horn. */
export function startZoneAlarm(zone: string): void {
  stopZoneAlarm();
  const casino = zone === "casino";
  const a = new Audio(casino ? "/sounds/notifier_ucla_voice_evac.ogg" : "/sounds/spectralert_horn.ogg");
  a.loop = true;
  // Toned WAY down — voice evac at 0.27, SpectrAlert horn very faint at 0.045.
  baseVol = casino ? 0.27 : 0.045;
  prox = 1; cur = a; applyVol();
  a.play().catch(() => {});
}

/** Scale the alarm volume by the player's proximity to the alarming building (0..1),
 *  so it's only audible near the horns/speaker-strobes — not across the whole map. */
export function setZoneAlarmGain(g: number): void { prox = Math.max(0, Math.min(1, g)); applyVol(); }

export function stopZoneAlarm(): void {
  if (cur) { cur.pause(); cur.currentTime = 0; cur = null; }
}
