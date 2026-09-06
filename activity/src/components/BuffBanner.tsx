/** Banner for the `buff` payload game settlements return when the player's
 *  winnings multiplier changed the payout (luck charm / curse / penalties /
 *  Lucky Hour pact) — the activity's version of the command embeds' notices. */

export interface BuffInfo {
  multiplier: number;
  sources: { type: string; multiplier?: number }[];
  amount_before: number;
  amount_after: number;
}

export function BuffBanner({ buff }: { buff?: BuffInfo | null }) {
  if (!buff) return null;
  const kinds = new Set((buff.sources ?? []).map((s) => s.type));
  const delta = buff.amount_after - buff.amount_before;

  if (kinds.has("curse_applied")) {
    return <div className="buff-banner curse">☠️ Cursed — your win was voided!</div>;
  }
  if (delta > 0) {
    const label = kinds.has("luck_charm") ? "🍀 Luck Charm" : "✨ Lucky Hour";
    return (
      <div className="buff-banner lucky">
        {label} boosted your payout by <b>+{delta.toLocaleString()}</b>
      </div>
    );
  }
  return (
    <div className="buff-banner penalty">
      ⚠️ Penalties reduced your payout by <b>−{Math.abs(delta).toLocaleString()}</b>
    </div>
  );
}
