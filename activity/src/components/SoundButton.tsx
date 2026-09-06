import { useEffect, useRef, useState } from "react";
import { getVolume, isMuted, playSound, playSoundThrottled, setMuted, setVolume } from "../sounds";

/** Global sound control — fixed next to the theme picker's 🎨 button.
 * Click opens a popover with a 0–200% volume slider and a mute toggle. */
export function SoundButton() {
  const [open, setOpen] = useState(false);
  const [muted, setM] = useState(isMuted);
  const [vol, setV] = useState(getVolume);
  const rootRef = useRef<HTMLDivElement | null>(null);

  // Dismiss when clicking/tapping anywhere outside (same pattern as ThemePicker).
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent | TouchEvent) => {
      const root = rootRef.current;
      if (root && e.target instanceof Node && !root.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("touchstart", onDown);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("touchstart", onDown);
    };
  }, [open]);

  const silent = muted || vol === 0;
  const icon = silent ? "🔇" : vol < 100 ? "🔉" : "🔊";

  function onSlide(v: number) {
    setV(v);
    setVolume(v);
    if (muted && v > 0) {
      setMuted(false);
      setM(false);
    }
    playSoundThrottled("tick", 130); // live feedback while dragging
  }

  return (
    <div className="sound-ctl" ref={rootRef}>
      {open && (
        <div className="sound-pop">
          <div className="sound-pop-row">
            <span className="sound-pop-val">{vol}%</span>
            <button
              className="sound-pop-mute"
              onClick={() => {
                const next = !muted;
                setMuted(next);
                setM(next);
                if (!next) playSound("chip"); // audible confirmation on unmute
              }}
            >
              {muted ? "Unmute" : "Mute"}
            </button>
          </div>
          <input
            type="range"
            min={0}
            max={200}
            step={5}
            value={vol}
            aria-label="Sound volume"
            onChange={(e) => onSlide(parseInt(e.target.value, 10))}
          />
          <div className="sound-pop-scale">
            <span>0%</span><span>100%</span><span>200%</span>
          </div>
        </div>
      )}
      <button
        className="sound-btn"
        title="Sound volume"
        aria-label="Sound volume"
        onClick={() => setOpen((o) => !o)}
      >
        {icon}
      </button>
    </div>
  );
}
