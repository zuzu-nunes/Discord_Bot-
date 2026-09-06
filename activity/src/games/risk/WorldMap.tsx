import { useMemo, useState } from "react";
import { TERRITORIES } from "./riskmap";
import { buildContinentBlobs, toSvg, VIEW_W, VIEW_H } from "./landmass";
import { playerColor, playerEdge, terrainFor } from "./colors";
import type { GameState } from "./types";

interface MapProps {
  state: GameState;
  colorMap: Record<string, number>;
  /** Slugs the player may click right now (white ring pulse). */
  selectable: Set<string>;
  /** Currently-selected source slug (glow). */
  selectedSource: string | null;
  /** Currently-selected target slug (glow). */
  selectedTarget: string | null;
  /** When true, non-selectable nodes are dimmed (targeting mode). */
  dimNonInteractive: boolean;
  /** Slug flashing red mid-battle (conquered morph). */
  flashSlug: string | null;
  onPick: (slug: string) => void;
}

// Pre-build adjacency line segments once; dedupe a<->b.
const ADJ_LINES: { a: string; b: string; water: boolean }[] = (() => {
  const seen = new Set<string>();
  const out: { a: string; b: string; water: boolean }[] = [];
  for (const [slug, t] of Object.entries(TERRITORIES)) {
    for (const nb of t.adj) {
      const key = slug < nb ? `${slug}|${nb}` : `${nb}|${slug}`;
      if (seen.has(key)) continue;
      seen.add(key);
      // "Water" crossings span far apart or cross continents (drawn dashed).
      const o = TERRITORIES[nb];
      const far = Math.hypot(t.x - o.x, t.y - o.y) > 0.18;
      const water = far || t.continent !== o.continent;
      out.push({ a: slug, b: nb, water });
    }
  }
  return out;
})();

export function WorldMap({
  state,
  colorMap,
  selectable,
  selectedSource,
  selectedTarget,
  dimNonInteractive,
  flashSlug,
  onPick,
}: MapProps) {
  const blobs = useMemo(() => buildContinentBlobs(), []);
  const [hover, setHover] = useState<string | null>(null);

  return (
    <svg
      className="risk-map"
      viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
      preserveAspectRatio="xMidYMid meet"
      role="img"
      aria-label="World conquest map"
    >
      <defs>
        <radialGradient id="rk-node-shine" cx="35%" cy="30%" r="75%">
          <stop offset="0%" stopColor="#ffffff" stopOpacity="0.55" />
          <stop offset="45%" stopColor="#ffffff" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#000000" stopOpacity="0.25" />
        </radialGradient>
        <filter id="rk-land-shadow" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="6" stdDeviation="9" floodColor="#000814" floodOpacity="0.55" />
        </filter>
      </defs>

      {/* faint lat/long grid */}
      <g className="rk-grid" aria-hidden="true">
        {Array.from({ length: 11 }, (_, i) => (
          <line key={`v${i}`} x1={(i / 10) * VIEW_W} y1={0} x2={(i / 10) * VIEW_W} y2={VIEW_H} />
        ))}
        {Array.from({ length: 7 }, (_, i) => (
          <line key={`h${i}`} x1={0} y1={(i / 6) * VIEW_H} x2={VIEW_W} y2={(i / 6) * VIEW_H} />
        ))}
      </g>

      {/* continents as organic landmasses */}
      <g className="rk-lands">
        {blobs.map((b) => {
          const t = terrainFor(b.slug);
          return (
            <g key={b.slug} className="rk-land">
              <path
                d={b.path}
                fill={t.fill}
                stroke={t.coast}
                strokeWidth={3.5}
                filter="url(#rk-land-shadow)"
              />
              {/* inner highlight rim */}
              <path d={b.path} fill="none" stroke={t.fill2} strokeWidth={1.4} opacity={0.5} className="rk-land-rim" />
              <text className="rk-cont-label" x={b.label.x} y={b.label.y - 6} fill={t.label} textAnchor="middle">
                {b.name}
              </text>
              <text className="rk-cont-bonus" x={b.label.x} y={b.label.y + 10} fill={t.label} textAnchor="middle">
                +{b.bonus} ARMIES
              </text>
            </g>
          );
        })}
      </g>

      {/* adjacency lines (under nodes) */}
      <g className="rk-adj" aria-hidden="true">
        {ADJ_LINES.map(({ a, b, water }) => {
          const pa = toSvg(TERRITORIES[a].x, TERRITORIES[a].y);
          const pb = toSvg(TERRITORIES[b].x, TERRITORIES[b].y);
          return (
            <line
              key={`${a}|${b}`}
              x1={pa.x}
              y1={pa.y}
              x2={pb.x}
              y2={pb.y}
              className={water ? "rk-link rk-link--water" : "rk-link"}
            />
          );
        })}
      </g>

      {/* territory nodes */}
      <g className="rk-nodes">
        {Object.entries(TERRITORIES).map(([slug, terr]) => {
          const p = toSvg(terr.x, terr.y);
          const ts = state.territories[slug];
          const owner = ts?.owner ?? null;
          const ci = owner != null ? colorMap[owner] : undefined;
          const fill = playerColor(ci);
          const edge = playerEdge(ci);
          const isSel = selectable.has(slug);
          const isSource = selectedSource === slug;
          const isTarget = selectedTarget === slug;
          const dimmed = dimNonInteractive && !isSel && !isSource && !isTarget;
          const flash = flashSlug === slug;
          const cls = [
            "rk-node",
            isSel ? "rk-node--selectable" : "",
            isSource || isTarget ? "rk-node--selected" : "",
            dimmed ? "rk-node--dim" : "",
            flash ? "rk-node--flash" : "",
            isSel || isSource || isTarget ? "rk-node--clickable" : "",
          ].join(" ");
          return (
            <g
              key={slug}
              className={cls}
              transform={`translate(${p.x} ${p.y})`}
              onClick={() => (isSel || isSource ? onPick(slug) : undefined)}
              onMouseEnter={() => setHover(slug)}
              onMouseLeave={() => setHover((h) => (h === slug ? null : h))}
            >
              {/* pulse ring for selectable */}
              {isSel && <circle className="rk-node-pulse" r={18} fill="none" stroke="#ffffff" />}
              <circle className="rk-node-disc" r={14} fill={fill} stroke={edge} strokeWidth={2.5} />
              <circle className="rk-node-shine" r={14} fill="url(#rk-node-shine)" />
              <text className="rk-node-armies" textAnchor="middle" dy={5}>
                {ts?.armies ?? 0}
              </text>
            </g>
          );
        })}
      </g>

      {/* hover tooltip (rendered last, on top) */}
      {hover && (() => {
        const terr = TERRITORIES[hover];
        const p = toSvg(terr.x, terr.y);
        const ts = state.territories[hover];
        const ownerName =
          ts?.owner != null ? state.players.find((pl) => pl.pid === ts.owner)?.name ?? "—" : "Unclaimed";
        const flip = p.x > VIEW_W * 0.72;
        const w = 168;
        const tx = flip ? p.x - w - 6 : p.x + 22;
        return (
          <g className="rk-tip" pointerEvents="none" transform={`translate(${tx} ${p.y - 24})`}>
            <rect width={w} height={42} rx={7} className="rk-tip-bg" />
            <text className="rk-tip-name" x={10} y={17}>{terr.name}</text>
            <text className="rk-tip-sub" x={10} y={33}>{ownerName} · {ts?.armies ?? 0} armies</text>
          </g>
        );
      })()}
    </svg>
  );
}
