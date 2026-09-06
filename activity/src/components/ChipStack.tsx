// ChipStack — a small CSS chip stack whose color/height steps with bet size.
//   <1k    single white chip
//   <10k   a few red chips
//   <100k  a green stack
//   >=100k a tall black stack
// Chip visuals live in cardtable.css (.chip-stack / .chip).

interface Tier {
  count: number;
  face: string;
  edge: string;
}

function tierFor(amount: number): Tier {
  if (amount >= 100_000) return { count: 6, face: "#222428", edge: "#000" };
  if (amount >= 10_000) return { count: 4, face: "#2f9e54", edge: "#0c3a1f" };
  if (amount >= 1_000) return { count: 3, face: "#d8434b", edge: "#6e1418" };
  return { count: 1, face: "#f2f3f5", edge: "#9aa0a8" };
}

export function ChipStack({ amount, horizontal }: { amount: number; horizontal?: boolean }) {
  if (!Number.isFinite(amount) || amount <= 0) return null;
  const { count, face, edge } = tierFor(amount);
  return (
    <span
      className={`chip-stack${horizontal ? " chip-stack--row" : ""}`}
      aria-label={`chip stack for ${amount}`}
      style={{ ["--chip-face" as string]: face, ["--chip-edge" as string]: edge }}
    >
      {Array.from({ length: count }, (_, i) => (
        <span key={i} className="chip" />
      ))}
    </span>
  );
}
