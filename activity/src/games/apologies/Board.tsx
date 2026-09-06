import { useMemo } from "react";
import {
  CELL,
  COLOUR_HEX,
  COLOUR_SOFT,
  GRID,
  SAFETY,
  TRACK,
  centre,
  homeCell,
  pawnCell,
  posKey,
  quadrantOf,
  safetyCell,
  startCell,
  trackCell,
} from "./geometry";
import type { Cell, Pos } from "./geometry";
import type { APState, Move, Player } from "./types";

const SIZE = GRID * CELL;

interface BoardProps {
  state: APState;
  /** The move currently being previewed, if any. */
  preview: Move | null;
  /** Pawn index the viewer has selected, to filter their move list. */
  selectedPawn: number | null;
  onSelectPawn: (pawn: number | null) => void;
}

function cellRect(cell: Cell, inset = 0.7) {
  return {
    x: cell.c * CELL + inset,
    y: cell.r * CELL + inset,
    width: CELL - inset * 2,
    height: CELL - inset * 2,
  };
}

/** Pawns are drawn at cell centres, nudged apart when they share a cell. */
function layoutPawns(players: Player[]) {
  const spots: {
    key: string;
    pid: string;
    pawn: number;
    colour: number;
    x: number;
    y: number;
    zone: string;
  }[] = [];
  for (const player of players) {
    const colour = player.colour ?? 0;
    const perCell = new Map<string, number>();
    player.pawns.forEach((pos, index) => {
      const cell = pawnCell(colour, pos, index);
      const key = `${cell.r},${cell.c}`;
      const seen = perCell.get(key) ?? 0;
      perCell.set(key, seen + 1);
      const { x, y } = centre(cell);
      // Only Home genuinely stacks; Start already has one slot per pawn.
      const nudge = pos.zone === "home" ? seen : 0;
      spots.push({
        key: `${player.pid}-${index}`,
        pid: player.pid,
        pawn: index,
        colour,
        x: x + (nudge % 2 === 0 ? -1.8 : 1.8),
        y: y + (nudge < 2 ? -1.8 : 1.8) * (pos.zone === "home" ? 1 : 0),
        zone: pos.zone,
      });
    });
  }
  return spots;
}

export function Board({ state, preview, selectedPawn, onSelectPawn }: BoardProps) {
  const geometry = state.geometry;
  const you = state.players.find((p) => p.pid === state.you) ?? null;
  const myColour = you?.colour ?? null;

  const slideByStart = useMemo(() => {
    const map = new Map<number, (typeof geometry.slides)[number]>();
    for (const slide of geometry.slides) map.set(slide.start, slide);
    return map;
  }, [geometry.slides]);

  const slidePathSquares = useMemo(() => {
    const map = new Map<number, number>(); // track index -> chute colour
    for (const slide of geometry.slides) {
      for (const square of slide.path) map.set(square, slide.colour);
    }
    return map;
  }, [geometry.slides]);

  // Squares the previewed move would land on, and pawns it would send home.
  const previewDests = useMemo(() => {
    const set = new Set<string>();
    if (preview) for (const d of preview.effects.dest) set.add(posKey(d.pos));
    return set;
  }, [preview]);

  const previewBumps = useMemo(() => {
    const set = new Set<string>();
    if (preview) for (const b of preview.effects.bumps) set.add(`${b.pid}-${b.pawn}`);
    return set;
  }, [preview]);

  const movablePawns = useMemo(() => {
    const set = new Set<number>();
    for (const move of state.your_moves) {
      set.add(move.pawn);
      if (move.pawn_b !== undefined) set.add(move.pawn_b);
    }
    return set;
  }, [state.your_moves]);

  const pawnSpots = useMemo(() => layoutPawns(state.players), [state.players]);

  return (
    <svg
      className="ap-board"
      viewBox={`-7 -7 ${SIZE + 14} ${SIZE + 14}`}
      role="img"
      aria-label="Apologies board"
    >
      {/* ── track squares ── */}
      {Array.from({ length: TRACK }, (_, i) => {
        const cell = trackCell(i);
        const quadrant = quadrantOf(i);
        const chuteColour = slidePathSquares.get(i);
        const isChuteStart = slideByStart.has(i);
        const isDest = previewDests.has(`track:${i}`);
        return (
          <rect
            key={`t${i}`}
            {...cellRect(cell)}
            rx={2}
            className={`ap-sq ${isDest ? "is-dest" : ""}`}
            fill={chuteColour !== undefined ? COLOUR_SOFT[chuteColour] : "var(--ap-square)"}
            stroke={isChuteStart ? COLOUR_HEX[chuteColour ?? quadrant] : "var(--ap-line)"}
            strokeWidth={isChuteStart ? 0.7 : 0.3}
          />
        );
      })}

      {/* ── slide chutes: a bar from the trigger square to where you end up ── */}
      {geometry.slides.map((slide) => {
        const from = centre(trackCell(slide.start));
        const to = centre(trackCell(slide.end));
        return (
          <g key={`slide-${slide.start}`} className="ap-slide">
            <line
              x1={from.x}
              y1={from.y}
              x2={to.x}
              y2={to.y}
              stroke={COLOUR_HEX[slide.colour]}
              strokeWidth={1.6}
              strokeLinecap="round"
              opacity={0.65}
            />
            <circle cx={from.x} cy={from.y} r={2.4} fill={COLOUR_HEX[slide.colour]} opacity={0.9} />
            <circle
              cx={to.x}
              cy={to.y}
              r={1.6}
              fill="none"
              stroke={COLOUR_HEX[slide.colour]}
              strokeWidth={0.8}
            />
          </g>
        );
      })}

      {/* ── per-colour furniture: safety lane, Home, Start pen ── */}
      {[0, 1, 2, 3].map((colour) => {
        const seated = state.players.find((p) => p.colour === colour);
        const dim = !seated;
        return (
          <g key={`c${colour}`} opacity={dim ? 0.22 : 1}>
            {/* the turn-off from the track into the safety lane */}
            <line
              x1={centre(trackCell(geometry.home_entry[colour])).x}
              y1={centre(trackCell(geometry.home_entry[colour])).y}
              x2={centre(safetyCell(colour, 0)).x}
              y2={centre(safetyCell(colour, 0)).y}
              stroke={COLOUR_HEX[colour]}
              strokeWidth={0.8}
              strokeDasharray="1.5 1.2"
              opacity={0.8}
            />
            {Array.from({ length: SAFETY }, (_, i) => {
              const cell = safetyCell(colour, i);
              return (
                <rect
                  key={`s${colour}-${i}`}
                  {...cellRect(cell)}
                  rx={2}
                  className={`ap-sq ${previewDests.has(`safety:${i}`) && colour === myColour ? "is-dest" : ""}`}
                  fill={COLOUR_SOFT[colour]}
                  stroke={COLOUR_HEX[colour]}
                  strokeWidth={0.35}
                />
              );
            })}
            <rect
              {...cellRect(homeCell(colour), 0.2)}
              rx={2.6}
              className={`ap-home ${previewDests.has("home:0") && colour === myColour ? "is-dest" : ""}`}
              fill={COLOUR_HEX[colour]}
              opacity={0.82}
            />
            <text
              className="ap-home-label"
              x={centre(homeCell(colour)).x}
              y={centre(homeCell(colour)).y + 0.9}
              textAnchor="middle"
            >
              ★
            </text>
            {Array.from({ length: 4 }, (_, i) => (
              <rect
                key={`p${colour}-${i}`}
                {...cellRect(startCell(colour, i), 1.4)}
                rx={3}
                fill="none"
                stroke={COLOUR_HEX[colour]}
                strokeWidth={0.35}
                strokeDasharray="1 1"
              />
            ))}
          </g>
        );
      })}

      {/* ── pawns ── */}
      {pawnSpots.map((spot) => {
        const isMine = spot.pid === state.you;
        const isSelected = isMine && selectedPawn === spot.pawn;
        const willBump = previewBumps.has(`${spot.pid}-${spot.pawn}`);
        const canPick = isMine && state.your_turn && movablePawns.has(spot.pawn);
        return (
          <g
            key={spot.key}
            className={`ap-pawn ${canPick ? "is-pickable" : ""} ${isSelected ? "is-selected" : ""} ${
              willBump ? "is-doomed" : ""
            }`}
            onClick={
              canPick ? () => onSelectPawn(isSelected ? null : spot.pawn) : undefined
            }
            role={canPick ? "button" : undefined}
            aria-label={
              canPick ? `Pawn ${spot.pawn + 1}` : undefined
            }
          >
            <circle
              cx={spot.x}
              cy={spot.y}
              r={3.4}
              fill={COLOUR_HEX[spot.colour]}
              stroke={isSelected ? "#fff" : "rgba(0,0,0,0.45)"}
              strokeWidth={isSelected ? 1.1 : 0.5}
            />
            <text className="ap-pawn-num" x={spot.x} y={spot.y + 1.25} textAnchor="middle">
              {spot.pawn + 1}
            </text>
          </g>
        );
      })}

      {/* ── preview: ghost markers on the squares the move lands on ── */}
      {preview?.effects.dest.map((d) => {
        const colour = myColour ?? 0;
        const cell = ghostCell(colour, d.pos, d.pawn);
        const { x, y } = centre(cell);
        return (
          <circle
            key={`ghost-${d.pawn}`}
            className="ap-ghost"
            cx={x}
            cy={y}
            r={4.4}
            fill="none"
            stroke={COLOUR_HEX[colour]}
            strokeWidth={0.9}
          />
        );
      })}
    </svg>
  );
}

function ghostCell(colour: number, pos: Pos, pawn: number): Cell {
  return pawnCell(colour, pos, pawn);
}
