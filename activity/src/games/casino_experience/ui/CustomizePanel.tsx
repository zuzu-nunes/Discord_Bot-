import { memo } from "react";
import { SKINS, HAIRS, SHIRTS, PANTS, HATS, OUTFITS, SKIN_PRESETS } from "../avatars";
import type { AvatarLook } from "../types";

export interface CustomizePanelProps {
  look: AvatarLook;
  onClose: () => void;
  changeLook: (patch: Partial<AvatarLook>) => void;
  /** Gates the adult anatomy sliders to inside the strip club. */
  inStripClub: boolean;
}

/** Avatar customiser — character presets plus per-part swatches and sliders.
 *
 *  memo'd with stable props, so it stops re-rendering on every 12 Hz snapshot
 *  tick just for sharing a component body with the HUD. */
export const CustomizePanel = memo(function CustomizePanel({ look, onClose, changeLook, inStripClub }: CustomizePanelProps) {
  return (
    <div className="ce-modal-veil" onClick={() => onClose()}>
      <div className="ce-customizer" onClick={(e) => e.stopPropagation()}>
        <h2>🎨 Customize your avatar</h2>
        {/* Quick character presets — apply a whole themed look at once. */}
        <div className="ce-preset-label">Characters</div>
        <div className="ce-presets">
          {SKIN_PRESETS.map((p) => (
            <button key={p.name} className="ce-preset-btn" title={p.name} onClick={() => changeLook(p.look)}>
              <span className="ce-preset-emoji">{p.emoji}</span>
              <span className="ce-preset-name">{p.name}</span>
            </button>
          ))}
        </div>
        <SwatchRow label="Skin" items={SKINS} value={look.skin} onPick={(i) => changeLook({ skin: i })} />
        <SwatchRow label="Hair" items={HAIRS} value={look.hair} onPick={(i) => changeLook({ hair: i })} />
        <SwatchRow label="Shirt" items={SHIRTS} value={look.shirt} onPick={(i) => changeLook({ shirt: i })} />
        <SwatchRow label="Pants" items={PANTS} value={look.pants} onPick={(i) => changeLook({ pants: i })} />
        <SwatchRow label="Hat" items={HATS} value={look.hat} onPick={(i) => changeLook({ hat: i })} showName />
        {/* Body gender (affects the strip-club approach + nude body) */}
        <div className="ce-swatch-row">
          <span className="ce-swatch-label">Body</span>
          <div className="ce-outfit-chips">
            {(["male", "female"] as const).map((g) => (
              <button
                key={g}
                className={`ce-outfit-chip${(look.gender ?? "male") === g ? " active" : ""}`}
                onClick={() => changeLook({ gender: g })}
              >{g === "male" ? "♂ Male" : "♀ Female"}</button>
            ))}
          </div>
        </div>
        {/* Anatomy sliders — strip-club only (adult). Gender-specific, persisted. */}
        {inStripClub && (
          <div className="ce-anatomy">
            <div className="ce-anatomy-label">Anatomy (strip club)</div>
            {(look.gender ?? "male") === "male" ? (
              <>
                <SliderRow label="Length" value={look.penisLen ?? 0.5} onChange={(v) => changeLook({ penisLen: v })} />
                <SliderRow label="Girth" value={look.penisGirth ?? 0.5} onChange={(v) => changeLook({ penisGirth: v })} />
                <SliderRow label="Balls" value={look.ballsSize ?? 0.5} onChange={(v) => changeLook({ ballsSize: v })} />
              </>
            ) : (
              <>
                <SliderRow label="Breasts" value={look.breastSize ?? 0.5} onChange={(v) => changeLook({ breastSize: v })} />
                <SliderRow label="Tightness" value={look.tightness ?? 0.5} onChange={(v) => changeLook({ tightness: v })} />
              </>
            )}
          </div>
        )}
        {/* Outfit style (no colour — text chips) */}
        <div className="ce-swatch-row">
          <span className="ce-swatch-label">Outfit</span>
          <div className="ce-outfit-chips">
            {OUTFITS.map((o, i) => (
              <button
                key={o.name}
                className={`ce-outfit-chip${(look.outfit ?? 0) === i ? " active" : ""}`}
                onClick={() => changeLook({ outfit: i })}
              >{o.name}</button>
            ))}
          </div>
        </div>
        <button className="ce-done" onClick={() => onClose()}>Done</button>
      </div>
    </div>
  );
});

function SliderRow({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <div className="ce-slider-row">
      <span className="ce-slider-label">{label}</span>
      <input
        className="ce-slider"
        type="range" min={0} max={1} step={0.05} value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
      />
    </div>
  );
}

function SwatchRow({
  label, items, value, onPick, showName,
}: {
  label: string;
  items: { name: string; color: number }[];
  value: number;
  onPick: (i: number) => void;
  showName?: boolean;
}) {
  return (
    <div className="ce-swatch-row">
      <span className="ce-swatch-label">{label}</span>
      <div className="ce-swatches">
        {items.map((it, i) => (
          <button
            key={i}
            className={`ce-swatch ${i === value ? "sel" : ""}`}
            title={it.name}
            onClick={() => onPick(i)}
            style={{ background: it.color === 0 ? "transparent" : `#${it.color.toString(16).padStart(6, "0")}` }}
          >
            {it.color === 0 ? "∅" : ""}
            {showName && <span className="ce-swatch-name">{it.name}</span>}
          </button>
        ))}
      </div>
    </div>
  );
}
