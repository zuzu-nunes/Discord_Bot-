// Player & terrain color palettes for the Risk map.

/** Strong, distinct player colors assigned by seat order. */
export const PLAYER_COLORS = [
  "#e0414b", // red
  "#3d7bff", // blue
  "#36c46a", // green
  "#f2c14e", // gold
  "#a86bdb", // purple
] as const;

/** Darker rim shade per player color, for disc edges. */
export const PLAYER_EDGES = [
  "#7d1d23",
  "#1c3d8a",
  "#176b38",
  "#8a6716",
  "#5a3580",
] as const;

/** Map a player pid -> stable index based on the ordered players list. */
export function buildColorMap(pids: string[]): Record<string, number> {
  const m: Record<string, number> = {};
  pids.forEach((pid, i) => {
    m[pid] = i % PLAYER_COLORS.length;
  });
  return m;
}

export function playerColor(idx: number | undefined): string {
  if (idx == null || idx < 0) return "#5b6573";
  return PLAYER_COLORS[idx % PLAYER_COLORS.length];
}

export function playerEdge(idx: number | undefined): string {
  if (idx == null || idx < 0) return "#2a303a";
  return PLAYER_EDGES[idx % PLAYER_EDGES.length];
}

/** Terrain tint per continent — stylized atlas look. */
interface Terrain {
  fill: string;
  fill2: string; // inner highlight
  coast: string; // coastline stroke
  label: string; // small-caps continent label color
}

export const TERRAIN: Record<string, Terrain> = {
  // NA tundra green-grey
  north_america: { fill: "#5c7a6b", fill2: "#7a9988", coast: "#33493e", label: "#dff0e6" },
  // SA jungle green
  south_america: { fill: "#4f7a3e", fill2: "#6f9c58", coast: "#2c4720", label: "#e2f4d4" },
  // Africa sand
  africa: { fill: "#b59a55", fill2: "#d4ba76", coast: "#7d6326", label: "#f6eccf" },
  // Europe slate
  europe: { fill: "#5f6f86", fill2: "#7e8ea6", coast: "#374255", label: "#e3e9f4" },
  // Asia steppe
  asia: { fill: "#9a7d4e", fill2: "#bb9c68", coast: "#5f4a26", label: "#f4e9cf" },
  // Australia outback
  australia: { fill: "#a65a3c", fill2: "#c47a54", coast: "#6c3320", label: "#f7ddcf" },
};

export function terrainFor(continent: string): Terrain {
  return TERRAIN[continent] ?? { fill: "#5b6573", fill2: "#76808e", coast: "#333a44", label: "#e0e4ea" };
}
