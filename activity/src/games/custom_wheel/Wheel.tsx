import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import type { WheelItem, WheelSpin } from "./types";
import type { WheelPalette } from "./themes";

const TWO_PI = Math.PI * 2;
const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);

/** A canvas wheel with item titles on each segment. When a new `spin` (by nonce)
 *  arrives it eases — over `spin.duration_ms`, after several full turns — to land
 *  the `spin.target` segment under the fixed top pointer, then highlights it and
 *  fires `onSpinEnd`. The server chooses the target, so every client agrees.
 *
 *  `size` is the max cap (px). The wrapper is CSS-sized responsively (see
 *  custom_wheel.css) and a ResizeObserver feeds the actual measured size back so
 *  the wheel grows to fill extra space when the window is maximized while staying
 *  crisp at any devicePixelRatio. */
export function Wheel({ items, spin, palette, size = 320, onSpinEnd }: {
  items: WheelItem[];
  spin: WheelSpin | null;
  palette: WheelPalette;
  size?: number;
  onSpinEnd?: (label: string) => void;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rotationRef = useRef(0);
  const rafRef = useRef(0);
  const lastNonceRef = useRef<number | null>(null);
  const highlightRef = useRef<number | null>(null);
  const onEndRef = useRef(onSpinEnd);
  onEndRef.current = onSpinEnd;

  // Latest render inputs, read by the rAF tick (so it never animates stale data).
  const itemsRef = useRef(items);
  itemsRef.current = items;
  const paletteRef = useRef(palette);
  paletteRef.current = palette;

  // Actual on-screen size, measured from the responsively-sized wrapper. The rAF
  // tick reads it through a ref so an in-flight spin stays crisp across resizes.
  const [renderSize, setRenderSize] = useState(size);
  const sizeRef = useRef(renderSize);
  sizeRef.current = renderSize;

  const draw = (rotation: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const size = sizeRef.current;
    const list = itemsRef.current;
    const pal = paletteRef.current;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const px = Math.round(size * dpr);
    if (canvas.width !== px) { canvas.width = px; canvas.height = px; }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);
    const cx = size / 2, cy = size / 2, r = size / 2 - 6;
    const n = Math.max(list.length, 1);
    const seg = TWO_PI / n;

    // Outer rim.
    ctx.beginPath();
    ctx.arc(cx, cy, r + 4, 0, TWO_PI);
    ctx.fillStyle = pal.rim;
    ctx.fill();

    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(rotation);
    for (let i = 0; i < list.length; i++) {
      const a0 = -Math.PI / 2 + i * seg;
      const a1 = a0 + seg;
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, r, a0, a1);
      ctx.closePath();
      ctx.fillStyle = pal.segments[i % pal.segments.length];
      ctx.fill();
      if (highlightRef.current === i) {
        ctx.fillStyle = "rgba(255,255,255,0.22)";
        ctx.fill();
      }
      ctx.lineWidth = 2;
      ctx.strokeStyle = "rgba(0,0,0,0.28)";
      ctx.stroke();

      // Radial label, read from the rim inward.
      ctx.save();
      ctx.rotate(a0 + seg / 2);
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillStyle = pal.text;
      const maxW = r - 26;
      // Base size follows the slice arc (more items -> thinner slices -> smaller),
      // then shrink further per-label so longer text fits the slice width before
      // we fall back to truncation. MIN_FONT keeps it legible.
      const MIN_FONT = 8;
      const baseSize = Math.max(9, Math.min(18, seg * r * 0.5));
      let text = list[i].label;
      ctx.font = `700 ${baseSize}px system-ui, sans-serif`;
      const baseW = ctx.measureText(text).width;
      let fontSize = baseSize;
      if (baseW > maxW) {
        fontSize = Math.max(MIN_FONT, baseSize * (maxW / baseW));
        ctx.font = `700 ${fontSize}px system-ui, sans-serif`;
      }
      // Truncate only what still overflows once we've hit the font floor.
      if (ctx.measureText(text).width > maxW) {
        while (text.length > 1 && ctx.measureText(text + "…").width > maxW) text = text.slice(0, -1);
        text += "…";
      }
      ctx.fillText(text, r - 12, 0);
      ctx.restore();
    }
    ctx.restore();

    // Center hub.
    ctx.beginPath();
    ctx.arc(cx, cy, 17, 0, TWO_PI);
    ctx.fillStyle = pal.hub;
    ctx.fill();
    ctx.lineWidth = 3;
    ctx.strokeStyle = pal.rim;
    ctx.stroke();
  };

  // Measure the wrapper (CSS-sized via vmin/cap) and keep the canvas buffer in
  // sync so the wheel scales up with available space and re-renders crisply.
  useEffect(() => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const measure = () => {
      const w = Math.round(wrap.clientWidth);
      if (w > 0) setRenderSize(w);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, []);

  // Redraw whenever the items / theme / measured size change (idle, between spins).
  useEffect(() => {
    draw(rotationRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, palette, renderSize]);

  // Animate on each new spin (identified by nonce).
  useEffect(() => {
    if (!spin || spin.nonce === lastNonceRef.current) return;
    lastNonceRef.current = spin.nonce;
    highlightRef.current = null;
    const n = Math.max(spin.count, 1);
    const seg = TWO_PI / n;
    const start = rotationRef.current;
    // Rotation that puts segment `target`'s center under the top pointer.
    const desired = -((spin.target + 0.5) * seg);
    const startMod = ((start % TWO_PI) + TWO_PI) % TWO_PI;
    const desiredMod = ((desired % TWO_PI) + TWO_PI) % TWO_PI;
    let delta = desiredMod - startMod;
    if (delta <= 0.0001) delta += TWO_PI; // always spin forward
    const TURNS = 6;
    const final = start + delta + TURNS * TWO_PI;
    const dur = Math.max(500, spin.duration_ms);
    const t0 = performance.now();
    cancelAnimationFrame(rafRef.current);
    const tick = (now: number) => {
      const t = Math.min(1, (now - t0) / dur);
      rotationRef.current = start + (final - start) * easeOutCubic(t);
      draw(rotationRef.current);
      if (t < 1) {
        rafRef.current = requestAnimationFrame(tick);
      } else {
        highlightRef.current = spin.target;
        draw(rotationRef.current);
        onEndRef.current?.(spin.label);
      }
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spin?.nonce]);

  useEffect(() => () => cancelAnimationFrame(rafRef.current), []);

  return (
    <div ref={wrapRef} className="cw-wheel" style={{ "--cw-wheel-max": `${size}px` } as CSSProperties}>
      <div className="cw-pointer" aria-hidden />
      <canvas ref={canvasRef} />
    </div>
  );
}
