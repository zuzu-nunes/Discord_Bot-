export interface Body {
  x: number;
  y: number;
  mass: number;
  radius: number;
  type: "planet" | "black_hole" | "boost";
  color: number;
  boostAngle?: number;     // radians; direction of impulse in screen coords
  boostStrength?: number;  // px/s added to velocity
}

export interface Level {
  id: number;
  name: string;
  par: number;
  flavor: string;
  tee: { x: number; y: number };
  goal: { x: number; y: number };
  goalRadius: number;
  bodies: Body[];
  theme?: "default" | "nebula" | "ice" | "lava";
}

// Canvas: 760 × 520. Gravity constant G = 120 (see scene.ts).
// Black holes use reduced mass (~35–40k) because G=120 would make them too
// aggressive at the original 130–160k; standard planets kept near 22–46k.
export const LEVELS: Level[] = [
  {
    id: 1,
    name: "Gentle Orbit",
    par: 3,
    flavor: "One planet. Find the curve.",
    tee: { x: 80, y: 390 },
    goal: { x: 680, y: 130 },
    goalRadius: 22,
    bodies: [
      {
        x: 380, y: 260,
        mass: 22000, radius: 32,
        type: "planet", color: 0xe08c48,
      },
    ],
  },
  {
    id: 2,
    name: "Binary Crossing",
    par: 3,
    flavor: "Two balanced stars — thread the gap.",
    tee: { x: 80, y: 260 },
    goal: { x: 680, y: 260 },
    goalRadius: 22,
    bodies: [
      {
        x: 250, y: 175,
        mass: 16000, radius: 26,
        type: "planet", color: 0x4a8eda,
      },
      {
        x: 510, y: 345,
        mass: 16000, radius: 26,
        type: "planet", color: 0x4a8eda,
      },
    ],
  },
  {
    id: 3,
    name: "The Slingshot",
    par: 4,
    flavor: "Let the giant star bend your path.",
    tee: { x: 80, y: 420 },
    goal: { x: 680, y: 420 },
    goalRadius: 22,
    bodies: [
      {
        x: 530, y: 190,
        mass: 46000, radius: 40,
        type: "planet", color: 0xd4572e,
      },
    ],
  },
  {
    id: 4,
    name: "Black Hole Bypass",
    par: 4,
    flavor: "The void hungers. Do not feed it.",
    tee: { x: 80, y: 130 },
    goal: { x: 680, y: 390 },
    goalRadius: 22,
    bodies: [
      {
        x: 380, y: 260,
        mass: 40000, radius: 34,
        type: "black_hole", color: 0x220033,
      },
      {
        x: 210, y: 390,
        mass: 12000, radius: 22,
        type: "planet", color: 0x4aeda8,
      },
    ],
  },
  {
    id: 5,
    name: "Archipelago",
    par: 5,
    flavor: "Four worlds. Many paths.",
    tee: { x: 80, y: 430 },
    goal: { x: 680, y: 90 },
    goalRadius: 22,
    bodies: [
      { x: 200, y: 165, mass: 13000, radius: 23, type: "planet", color: 0xe0c848 },
      { x: 385, y: 350, mass: 13000, radius: 23, type: "planet", color: 0xe0c848 },
      { x: 555, y: 165, mass: 13000, radius: 23, type: "planet", color: 0xe0c848 },
      { x: 315, y: 215, mass:  9000, radius: 19, type: "planet", color: 0xe09048 },
    ],
  },
  {
    id: 6,
    name: "The Gauntlet",
    par: 6,
    flavor: "Two voids, two boosts. Chart your course.",
    tee: { x: 80, y: 260 },
    goal: { x: 680, y: 260 },
    goalRadius: 22,
    bodies: [
      {
        x: 260, y: 175,
        mass: 35000, radius: 30,
        type: "black_hole", color: 0x330022,
      },
      {
        x: 500, y: 345,
        mass: 35000, radius: 30,
        type: "black_hole", color: 0x330022,
      },
      {
        x: 380, y: 260,
        mass: 14000, radius: 24,
        type: "planet", color: 0x7a4eda,
      },
      // Top boost ring: pushes probe downward (+y in screen coords)
      {
        x: 380, y: 100,
        mass: 0, radius: 22,
        type: "boost", color: 0x00e8ff,
        boostAngle: Math.PI / 2, boostStrength: 340,
      },
      // Bottom boost ring: pushes probe upward (-y in screen coords)
      {
        x: 380, y: 420,
        mass: 0, radius: 22,
        type: "boost", color: 0x00e8ff,
        boostAngle: -Math.PI / 2, boostStrength: 340,
      },
    ],
  },

  // ── Biome levels ────────────────────────────────────────────────────────────

  {
    id: 7,
    name: "Nebula Drift",
    par: 4,
    flavor: "Two stars in the purple mist — thread the gap.",
    tee: { x: 80, y: 270 },
    goal: { x: 680, y: 270 },
    goalRadius: 22,
    theme: "nebula",
    bodies: [
      {
        x: 255, y: 155,
        mass: 28000, radius: 28,
        type: "planet", color: 0xcc44ff,
      },
      {
        x: 505, y: 385,
        mass: 28000, radius: 28,
        type: "planet", color: 0xff44cc,
      },
    ],
  },

  {
    id: 8,
    name: "Ice Field",
    par: 4,
    flavor: "A frozen giant flanked by launch rings.",
    tee: { x: 80, y: 420 },
    goal: { x: 680, y: 100 },
    goalRadius: 22,
    theme: "ice",
    bodies: [
      {
        x: 400, y: 245,
        mass: 72000, radius: 38,
        type: "planet", color: 0x55ccee,
      },
      // Upper-left ring — kicks probe toward upper-right
      {
        x: 205, y: 145,
        mass: 0, radius: 20,
        type: "boost", color: 0x00f0ff,
        boostAngle: -Math.PI / 5, boostStrength: 350,
      },
      // Lower-right ring — kicks probe toward upper-left
      {
        x: 590, y: 375,
        mass: 0, radius: 20,
        type: "boost", color: 0x00f0ff,
        boostAngle: Math.PI * 0.78, boostStrength: 350,
      },
    ],
  },

  {
    id: 9,
    name: "Lava Core",
    par: 5,
    flavor: "The dying star's gravity is ravenous. Orbit, don't spiral.",
    tee: { x: 80, y: 430 },
    goal: { x: 680, y: 90 },
    goalRadius: 22,
    theme: "lava",
    bodies: [
      // Massive central core
      {
        x: 380, y: 265,
        mass: 95000, radius: 44,
        type: "planet", color: 0xff3300,
      },
      // Flanking lava moons
      {
        x: 195, y: 135,
        mass: 22000, radius: 22,
        type: "planet", color: 0xff7700,
      },
      {
        x: 565, y: 395,
        mass: 22000, radius: 22,
        type: "planet", color: 0xff7700,
      },
      // Small upper-right ember moon
      {
        x: 570, y: 135,
        mass: 14000, radius: 16,
        type: "planet", color: 0xffaa00,
      },
    ],
  },
];
