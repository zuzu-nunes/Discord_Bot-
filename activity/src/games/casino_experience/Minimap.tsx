// Top-down canvas minimap for the Casino Experience. Pure 2D — drawn from the
// same layout.ts data the building is built from, so it can never drift from
// the real floor plan. The static layer (rooms/walls/stairs/venues) is
// pre-rendered once per floor to an offscreen canvas; the per-tick redraw just
// blits it and stamps the player arrow + remote dots (~7 Hz, trivial cost).
import { useEffect, useRef } from "react";
import { ROOMS, WALLS, STAIRS, ELEVATORS, WORLD, type RoomSpec, type WallSpec } from "./layout";
import type { FloorPlayer, LocalPose } from "./types";

// Las Vegas Blvd venues are decor-built (not layout.ts rooms). Rects mirror
// scene.ts STRIP_CAM_ROOMS / ALARM_ZONES — keep in sync when the street grows.
const STREET_VENUES: { name: string; minX: number; maxX: number; minZ: number; maxZ: number; fill: string }[] = [
  { name: "Rusty Anchor", minX: -44, maxX: -11, minZ: -146, maxZ: -99, fill: "rgba(146,101,44,0.30)" },
  { name: "Sapphire", minX: 11, maxX: 44, minZ: -146, maxZ: -99, fill: "rgba(190,60,150,0.28)" },
  { name: "The Nugget", minX: 48, maxX: 82, minZ: -174, maxZ: -99, fill: "rgba(212,168,50,0.28)" },
  { name: "Apex Karting", minX: 84, maxX: 156, minZ: -268, maxZ: -99, fill: "rgba(60,170,190,0.28)" },
  { name: "The Starlite", minX: -74, maxX: -48, minZ: -60, maxZ: -10, fill: "rgba(150,80,200,0.28)" },
  { name: "Bank", minX: -64, maxX: -46, minZ: -119, maxZ: -99, fill: "rgba(70,170,110,0.28)" },
];

const MAP_W = 188; // CSS px width of the canvas (device-pixel scaled at draw time)

/** Canvas rotation for the player arrow. Avatars face +z at yaw 0 (see
 *  avatars.ts); +z/north is map-up and world +x is map-LEFT (mirrored
 *  top-down projection). The arrow polygon points along canvas +x at 0. */
export function mapHeading(ry: number): number {
  return Math.atan2(-Math.cos(ry), -Math.sin(ry));
}

/** Per-floor view extent: floor 0 shows the whole strip; upper floors crop to
 *  the tower + club annex so the map isn't mostly empty street. */
export function extentFor(floor: number) {
  return floor === 0
    ? { minX: WORLD.minX, maxX: WORLD.maxX, minZ: WORLD.minZ, maxZ: WORLD.maxZ }
    : { minX: -46, maxX: 66, minZ: -38, maxZ: 58 };
}

function roomFill(r: RoomSpec): string {
  if (r.annex) return "rgba(140,70,220,0.26)";
  if (r.dim) return "rgba(190,150,60,0.20)";
  if (r.service) return "rgba(120,130,145,0.20)";
  if (r.open) return "rgba(60,160,120,0.18)";
  return "rgba(150,165,205,0.16)";
}

export function Minimap({ getPose, getPlayers }: {
  getPose: () => LocalPose | null;
  getPlayers: () => FloorPlayer[];
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const staticRef = useRef<{ floor: number; canvas: HTMLCanvasElement } | null>(null);

  useEffect(() => {
    const tick = () => {
      const canvas = canvasRef.current;
      const pose = getPose();
      if (!canvas || !pose) return;
      const floor = pose.floor ?? 0;
      const ext = extentFor(floor);
      const spanX = ext.maxX - ext.minX, spanZ = ext.maxZ - ext.minZ;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const cssH = Math.round((MAP_W * spanZ) / spanX);
      const W = MAP_W * dpr, H = cssH * dpr;
      if (canvas.width !== W || canvas.height !== H) {
        canvas.width = W; canvas.height = H;
        canvas.style.width = `${MAP_W}px`; canvas.style.height = `${cssH}px`;
        staticRef.current = null; // extent changed → rebuild the static layer
      }
      const sx = W / spanX, sz = H / spanZ;
      // Top-down view of a right-handed world with +z (north) up: +x points
      // LEFT on screen (mirror), else the map reads horizontally flipped.
      const px = (x: number) => (ext.maxX - x) * sx;
      const pz = (z: number) => (ext.maxZ - z) * sz; // +z (north) is up

      // ── Static layer (rebuilt only on floor/extent change) ──
      if (!staticRef.current || staticRef.current.floor !== floor) {
        const off = document.createElement("canvas");
        off.width = W; off.height = H;
        const g = off.getContext("2d")!;
        g.fillStyle = "rgba(8,10,18,0.9)";
        g.fillRect(0, 0, W, H);

        const box = (minX: number, maxX: number, minZ: number, maxZ: number, fill: string, stroke?: string) => {
          // Mirrored x: px(maxX) is the LEFT canvas edge of the rect.
          const x = px(maxX), y = pz(maxZ), w = (maxX - minX) * sx, h = (maxZ - minZ) * sz;
          g.fillStyle = fill; g.fillRect(x, y, w, h);
          if (stroke) { g.strokeStyle = stroke; g.lineWidth = dpr; g.strokeRect(x, y, w, h); }
        };
        const label = (name: string, minX: number, maxX: number, minZ: number, maxZ: number, size = 8) => {
          g.fillStyle = "rgba(255,255,255,0.62)";
          g.font = `600 ${size * dpr}px system-ui, sans-serif`;
          g.textAlign = "center"; g.textBaseline = "middle";
          g.fillText(name, px((minX + maxX) / 2), pz((minZ + maxZ) / 2), (maxX - minX) * sx - 4 * dpr);
        };

        if (floor === 0) {
          for (const v of STREET_VENUES) {
            box(v.minX, v.maxX, v.minZ, v.maxZ, v.fill, "rgba(255,255,255,0.22)");
            label(v.name, v.minX, v.maxX, v.minZ, v.maxZ);
          }
        }
        for (const r of ROOMS) {
          if (r.floor !== floor) continue;
          box(r.minX, r.maxX, r.minZ, r.maxZ, roomFill(r));
          const area = (r.maxX - r.minX) * (r.maxZ - r.minZ);
          if (area > 300) label(r.name, r.minX, r.maxX, r.minZ, r.maxZ, area > 900 ? 9 : 7.5);
        }
        // Walls: solid strokes with door gaps knocked back out in background color.
        g.lineCap = "butt";
        for (const w of WALLS as WallSpec[]) {
          if ((w.floor ?? 0) !== floor) continue;
          g.strokeStyle = w.half ? "rgba(255,255,255,0.20)" : "rgba(255,255,255,0.42)";
          g.lineWidth = dpr;
          g.beginPath(); g.moveTo(px(w.x1), pz(w.z1)); g.lineTo(px(w.x2), pz(w.z2)); g.stroke();
          if (w.doors) {
            g.strokeStyle = "rgba(8,10,18,0.95)"; g.lineWidth = 2 * dpr;
            for (const d of w.doors) {
              g.beginPath();
              if (w.x1 === w.x2) { g.moveTo(px(w.x1), pz(d.start)); g.lineTo(px(w.x1), pz(d.end)); }
              else { g.moveTo(px(d.start), pz(w.z1)); g.lineTo(px(d.end), pz(w.z1)); }
              g.stroke();
            }
          }
        }
        // Vertical circulation: stairs amber, lifts cyan (visible on every floor).
        for (const s of STAIRS.slice(0, 1)) box(s.minX, s.maxX, s.minZ, s.maxZ, "rgba(255,190,70,0.55)");
        for (const e of ELEVATORS) box(e.minX, e.maxX, e.minZ, e.maxZ, "rgba(80,220,255,0.55)");
        staticRef.current = { floor, canvas: off };
      }

      // ── Dynamic layer: blit static, stamp remotes + the player arrow ──
      const ctx = canvas.getContext("2d")!;
      ctx.clearRect(0, 0, W, H);
      ctx.drawImage(staticRef.current.canvas, 0, 0);
      ctx.fillStyle = "#7dffa2";
      for (const p of getPlayers()) {
        if ((p.floor ?? 0) !== floor) continue;
        ctx.beginPath(); ctx.arc(px(p.x), pz(p.z), 2.4 * dpr, 0, Math.PI * 2); ctx.fill();
      }
      // Local player: white heading arrow (avatars face +z at yaw 0 / map-up).
      const ax = px(pose.x), ay = pz(pose.z);
      const ang = mapHeading(pose.ry);
      ctx.save();
      ctx.translate(ax, ay); ctx.rotate(ang);
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = "rgba(0,0,0,0.7)"; ctx.lineWidth = dpr;
      ctx.beginPath();
      ctx.moveTo(5 * dpr, 0); ctx.lineTo(-3.4 * dpr, 3 * dpr); ctx.lineTo(-3.4 * dpr, -3 * dpr);
      ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.restore();
    };
    tick();
    const t = window.setInterval(tick, 150);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <canvas ref={canvasRef} className="ce-minimap" aria-label="Minimap" />;
}
