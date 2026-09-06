import { memo } from "react";
import {
  BRIGHTNESS_PCT_RANGE,
  type QualitySettings, type QualityPreset, type ReflectionLevel, type ToneMapCurve,
} from "../scene";
import type { WorldStyle } from "../worldStyle";

/** Preset tiers shown as the top row. */
export const QUALITY_TIERS: { id: QualityPreset; label: string; blurb: string }[] = [
  { id: "low", label: "Low", blurb: "Fastest — no AO/bloom/shadows" },
  { id: "medium", label: "Medium", blurb: "Bloom + shadows, no AO" },
  { id: "high", label: "High", blurb: "Full fidelity (default)" },
];

/** Boolean per-feature toggles, in display order. */
export const QUALITY_TOGGLES: { key: keyof QualitySettings; label: string; hint: string }[] = [
  { key: "dynamicRes", label: "Dynamic resolution", hint: "Auto-lower resolution under load" },
  { key: "smaa", label: "Antialiasing", hint: "Smooths jagged edges — cheap" },
  { key: "motes", label: "Dust & atmosphere", hint: "Airborne dust caught in the light — and falling blossom in Anime style" },
  { key: "shadows", label: "Shadows", hint: "Real-time shadow map" },
  { key: "bloom", label: "Neon bloom", hint: "Glow on neon/lights" },
  { key: "ao", label: "Ambient occlusion", hint: "Contact shadows — most expensive" },
];

/** World style — a full re-skin of the same world, so it belongs beside the other
 *  look-and-feel settings rather than in the avatar customiser. Unlike everything
 *  else in this panel it can't be applied live: the trees, roofs and palette are
 *  baked into the scene at build time, so switching rebuilds. */
export const WORLD_STYLE_CHOICES: { id: WorldStyle; label: string; blurb: string }[] = [
  { id: "vegas", label: "🎰 Vegas", blurb: "The Strip at 2am — neon, palms, black sky" },
  { id: "anime", label: "🌸 Anime", blurb: "Cherry blossom, paper lanterns, tiled roofs, dusk sky" },
];

export interface GraphicsPanelProps {
  quality: QualitySettings;
  onClose: () => void;
  applyPreset: (p: QualityPreset) => void;
  toggleQuality: (key: keyof QualitySettings) => void;
  setReflections: (level: ReflectionLevel) => void;
  setToneMap: (curve: ToneMapCurve) => void;
  toggleReduceStrobing: () => void;
  setBrightnessPct: (value: number) => void;
  worldStyle: WorldStyle;
  setWorldStyle: (s: WorldStyle) => void;
  /** True while the scene is tearing down + rebuilding after a style change. */
  restyling: boolean;
}

/** Graphics quality settings — presets + per-feature toggles, so weaker machines
 *  can drop the expensive passes instead of running crippled.
 *
 *  memo'd, and every prop is either the quality object or a stable useCallback,
 *  so the 12 Hz pose timer in CasinoExperience no longer re-renders this panel
 *  on every tick just by virtue of living in the same component body. */
export const GraphicsPanel = memo(function GraphicsPanel({
  quality, onClose, applyPreset, toggleQuality, setReflections, setToneMap,
  toggleReduceStrobing, setBrightnessPct, worldStyle, setWorldStyle, restyling,
}: GraphicsPanelProps) {
  return (
    <div className="ce-modal-veil" onClick={() => onClose()}>
      <div className="ce-customizer ce-graphics" onClick={(e) => e.stopPropagation()}>
        <h2>⚙️ Graphics & Style</h2>
        <p className="ce-gfx-note">
          On a low-power machine, drop to <b>Low</b> or <b>Medium</b> for a smoother frame rate.
          Settings are saved on this device.
        </p>
        <div className="ce-preset-label">World style</div>
        <div className="ce-gfx-presets">
          {WORLD_STYLE_CHOICES.map((s) => (
            <button
              key={s.id}
              className={`ce-gfx-preset${worldStyle === s.id ? " active" : ""}`}
              disabled={restyling}
              onClick={() => setWorldStyle(s.id)}
            >
              <span className="ce-gfx-preset-name">{s.label}</span>
              <span className="ce-gfx-preset-blurb">{s.blurb}</span>
            </button>
          ))}
        </div>
        <p className="ce-gfx-note">
          {restyling
            ? "Rebuilding the world…"
            : "Changing style reloads the world (a second or two). Everything stays where it is — same rooms, same tables, same track."}
        </p>
        <div className="ce-preset-label">Preset</div>
        <div className="ce-gfx-presets">
          {QUALITY_TIERS.map((t) => (
            <button
              key={t.id}
              className={`ce-gfx-preset${quality.preset === t.id ? " active" : ""}`}
              onClick={() => applyPreset(t.id)}
            >
              <span className="ce-gfx-preset-name">{t.label}</span>
              <span className="ce-gfx-preset-blurb">{t.blurb}</span>
            </button>
          ))}
        </div>
        <div className="ce-preset-label">
          Advanced {quality.preset === "custom" && <span className="ce-gfx-custom">· Custom</span>}
        </div>
        <div className="ce-gfx-toggles">
          {QUALITY_TOGGLES.map((tg) => (
            <button
              key={tg.key}
              className={`ce-gfx-toggle${quality[tg.key] ? " on" : ""}`}
              onClick={() => toggleQuality(tg.key)}
            >
              <span className="ce-gfx-toggle-main">
                <span className="ce-gfx-toggle-name">{tg.label}</span>
                <span className="ce-gfx-toggle-hint">{tg.hint}</span>
              </span>
              <span className="ce-gfx-switch" aria-hidden><span /></span>
            </button>
          ))}
        </div>
        <div className="ce-gfx-reflect">
          <span className="ce-gfx-toggle-main">
            <span className="ce-gfx-toggle-name">Reflections</span>
            <span className="ce-gfx-toggle-hint">“Some” keeps glass/metal, drops floors + fixtures</span>
          </span>
          <div className="ce-gfx-seg">
            {(["none", "some", "all"] as ReflectionLevel[]).map((lv) => (
              <button
                key={lv}
                className={`ce-gfx-seg-btn${quality.reflections === lv ? " active" : ""}`}
                onClick={() => setReflections(lv)}
              >
                {lv === "none" ? "None" : lv === "some" ? "Some" : "All"}
              </button>
            ))}
          </div>
        </div>
        <div className="ce-gfx-reflect">
          <span className="ce-gfx-toggle-main">
            <span className="ce-gfx-toggle-name">Colour response</span>
            <span className="ce-gfx-toggle-hint">“Vivid” keeps neon saturated at full brightness instead of washing it toward white. Same cost either way.</span>
          </span>
          <div className="ce-gfx-seg">
            {([["aces", "Classic"], ["agx", "Vivid"]] as [ToneMapCurve, string][]).map(([curve, label]) => (
              <button
                key={curve}
                className={`ce-gfx-seg-btn${quality.toneMap === curve ? " active" : ""}`}
                onClick={() => setToneMap(curve)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="ce-gfx-toggles">
          <button
            className={`ce-gfx-toggle${quality.reduceStrobing ? " on" : ""}`}
            onClick={toggleReduceStrobing}
          >
            <span className="ce-gfx-toggle-main">
              <span className="ce-gfx-toggle-name">Reduce strobing</span>
              <span className="ce-gfx-toggle-hint">Slow, gentle fire-alarm flashes instead of sharp strobe pops (photosensitivity)</span>
            </span>
            <span className="ce-gfx-switch" aria-hidden><span /></span>
          </button>
        </div>
        <div className="ce-gfx-bright">
          <span className="ce-gfx-toggle-main">
            <span className="ce-gfx-toggle-name">Brightness</span>
            <span className="ce-gfx-toggle-hint">Personal brightness — 0% is the tuned default; raise it if your screen runs dark, lower it for more ambiance.</span>
          </span>
          <div className="ce-gfx-bright-row">
            <input
              type="range"
              className="ce-gfx-slider"
              min={BRIGHTNESS_PCT_RANGE.min}
              max={BRIGHTNESS_PCT_RANGE.max}
              step={5}
              value={quality.brightnessPct}
              onChange={(e) => setBrightnessPct(parseFloat(e.target.value))}
              aria-label="Brightness"
            />
            <span className="ce-gfx-bright-val">
              {quality.brightnessPct === 0
                ? "Default"
                : `${quality.brightnessPct > 0 ? "+" : ""}${quality.brightnessPct}%`}
            </span>
          </div>
        </div>
        <button className="ce-done" onClick={() => onClose()}>Done</button>
      </div>
    </div>
  );
});
