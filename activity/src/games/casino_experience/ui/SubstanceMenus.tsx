import { memo } from "react";
import type { Station } from "../stations";
import type { SubstanceStateResult } from "../../../api";
import { DRINKS, DRUGS, type ViceItem } from "../vices";
import { SUBSTANCES, BUZZ_DRINKS, SAFETY_ITEMS } from "../substances";

export interface SubstanceMenusProps {
  subMenu: "dealer_sub" | "bar_buzz" | null;
  setSubMenu: (v: "dealer_sub" | "bar_buzz" | null) => void;
  subErr: string;
  setSubErr: (v: string) => void;
  subState: SubstanceStateResult | null;
  setSubState: (v: SubstanceStateResult | null) => void;
  setInMedbay: (v: boolean) => void;
  inMedbay: boolean;
  chaosToast: string;
  buying: string | null;
  buyDrink: (item: ViceItem) => void;
  purchaseSubstance: (itemId: string) => void;
  purchaseBuzzDrink: (itemId: string) => void;
  purchaseSafetyItem: (itemId: string) => void;
  active: Station | null;
}

/** The substance UI: the bar-buzz drink menu, the dealer's substance menu, the
 *  medbay overlay shown after an overdose, and the chaos-roll toast.
 *
 *  memo'd — none of it depends on the 12 Hz floor snapshot, so it has no
 *  business re-rendering with it. */
export const SubstanceMenus = memo(function SubstanceMenus(p: SubstanceMenusProps) {
  return (
    <>
        {p.subMenu === "bar_buzz" && (
          <div className="ce-modal-veil" onClick={() => { p.setSubMenu(null); p.setSubErr(""); }}>
            <div className="ce-vice-modal" onClick={(e) => e.stopPropagation()}>
              <h2>🍸 The Bar</h2>
              <p className="ce-vice-sub">
                Drinks fill the buzz meter. Peak buzz = best luck. Past the line = blackout. {p.subState ? `Current buzz: ${Math.round(p.subState.buzz * 100)}%` : ""}
              </p>
              <div className="ce-vice-list">
                {BUZZ_DRINKS.map((item) => (
                  <button key={item.id} className="ce-vice-item" disabled={!!p.buying} onClick={() => p.purchaseBuzzDrink(item.id)}>
                    <span className="ce-vice-item-emoji">{item.emoji}</span>
                    <span className="ce-vice-item-main">
                      <span className="ce-vice-item-name">{item.name}</span>
                      <span className="ce-vice-item-desc">{item.desc}</span>
                      <span className="ce-vice-item-stats">🍺 +{Math.round(item.buzzAdd * 100)}% buzz · 🍀 +{item.luckBoost}% luck</span>
                    </span>
                    <span className="ce-vice-item-price">{p.buying === item.id ? "…" : item.price.toLocaleString()}</span>
                  </button>
                ))}
                <div className="ce-sub-divider">Also available</div>
                {DRINKS.map((item) => (
                  <button key={item.id} className="ce-vice-item ce-vice-legacy" disabled={!!p.buying} onClick={() => p.buyDrink(item)}>
                    <span className="ce-vice-item-emoji">{item.emoji}</span>
                    <span className="ce-vice-item-main">
                      <span className="ce-vice-item-name">{item.name}</span>
                      <span className="ce-vice-item-desc">{item.desc}</span>
                      <span className="ce-vice-item-stats">🍀 +{item.luckPct}% · {item.durationSec}s</span>
                    </span>
                    <span className="ce-vice-item-price">{p.buying === item.id ? "…" : item.price.toLocaleString()}</span>
                  </button>
                ))}
                <div className="ce-sub-divider">Safety items</div>
                {SAFETY_ITEMS.filter((s) => s.action === "buzz_clear").map((item) => (
                  <button key={item.id} className="ce-vice-item ce-safety-item" disabled={!!p.buying} onClick={() => p.purchaseSafetyItem(item.id)}>
                    <span className="ce-vice-item-emoji">{item.emoji}</span>
                    <span className="ce-vice-item-main">
                      <span className="ce-vice-item-name">{item.name}</span>
                      <span className="ce-vice-item-desc">{item.desc}</span>
                    </span>
                    <span className="ce-vice-item-price">{p.buying === item.id ? "…" : item.price.toLocaleString()}</span>
                  </button>
                ))}
              </div>
              {p.subErr && <p className="ce-vice-err">⚠️ {p.subErr}</p>}
              <button className="ce-done" onClick={() => { p.setSubMenu(null); p.setSubErr(""); }}>Close</button>
            </div>
          </div>
        )}

        {/* Floor dealer substance menu */}
        {p.subMenu === "dealer_sub" && (
          <div className="ce-modal-veil" onClick={() => { p.setSubMenu(null); p.setSubErr(""); }}>
            <div className="ce-vice-modal ce-sub-modal" onClick={(e) => e.stopPropagation()}>
              <h2>🧥 The Floor Dealer</h2>
              <p className="ce-vice-sub">
                Psst. These change your game. And your view. Stacks raise the OD meter — watch it.
                {p.subState ? ` OD load: ${Math.round(p.subState.intox_load * 100)}%` : ""}
              </p>
              {/* Intox load bar */}
              {p.subState && p.subState.intox_load > 0 && (
                <div className="ce-intox-bar-wrap">
                  <div className="ce-intox-bar" style={{ width: `${p.subState.intox_load * 100}%`, background: p.subState.intox_load > 0.7 ? "#ff3b3b" : "#ffd24a" }} />
                  <span className="ce-intox-label">OD risk {Math.round(p.subState.intox_load * 100)}%</span>
                </div>
              )}
              <div className="ce-vice-list">
                {SUBSTANCES.map((sub) => {
                  const addic = p.subState?.addiction[sub.id] ?? 0;
                  const tol = p.subState?.tolerance[sub.id] ?? 0;
                  return (
                    <button key={sub.id} className={`ce-vice-item ce-sub-item ${sub.chipClass}`} disabled={!!p.buying} onClick={() => p.purchaseSubstance(sub.id)}>
                      <span className="ce-vice-item-emoji">{sub.emoji}</span>
                      <span className="ce-vice-item-main">
                        <span className="ce-vice-item-name">
                          {sub.name}
                          <span className={`ce-rarity ${sub.rarity}`}>{sub.rarity}</span>
                        </span>
                        <span className="ce-vice-item-desc">{sub.shortDesc}</span>
                        {(addic > 5 || tol > 5) && (
                          <span className="ce-sub-meters">
                            {addic > 5 && <span className="ce-addic">💉 {Math.round(addic)}%</span>}
                            {tol > 5 && <span className="ce-tol">🔄 tol {Math.round(tol)}%</span>}
                          </span>
                        )}
                      </span>
                      <span className="ce-vice-item-price">{p.buying === sub.id ? "…" : sub.price.toLocaleString()}</span>
                    </button>
                  );
                })}
                <div className="ce-sub-divider">Legacy stock</div>
                {DRUGS.map((item) => (
                  <button key={item.id} className="ce-vice-item ce-vice-legacy" disabled={!!p.buying} onClick={() => p.buyDrink(item)}>
                    <span className="ce-vice-item-emoji">{item.emoji}</span>
                    <span className="ce-vice-item-main">
                      <span className="ce-vice-item-name">{item.name}</span>
                      <span className="ce-vice-item-desc">{item.desc}</span>
                      <span className="ce-vice-item-stats">🍀 +{item.luckPct}% · {item.durationSec}s</span>
                    </span>
                    <span className="ce-vice-item-price">{p.buying === item.id ? "…" : item.price.toLocaleString()}</span>
                  </button>
                ))}
                <div className="ce-sub-divider">Safety items</div>
                {SAFETY_ITEMS.filter((s) => s.action !== "buzz_clear").map((item) => (
                  <button key={item.id} className="ce-vice-item ce-safety-item" disabled={!!p.buying} onClick={() => p.purchaseSafetyItem(item.id)}>
                    <span className="ce-vice-item-emoji">{item.emoji}</span>
                    <span className="ce-vice-item-main">
                      <span className="ce-vice-item-name">{item.name}</span>
                      <span className="ce-vice-item-desc">{item.desc}</span>
                    </span>
                    <span className="ce-vice-item-price">{p.buying === item.id ? "…" : item.price.toLocaleString()}</span>
                  </button>
                ))}
              </div>
              {p.subErr && <p className="ce-vice-err">⚠️ {p.subErr}</p>}
              <button className="ce-done" onClick={() => { p.setSubMenu(null); p.setSubErr(""); }}>Close</button>
            </div>
          </div>
        )}

        {/* Medbay overlay — shown after an OD event */}
        {p.inMedbay && (
          <div className="ce-medbay-veil">
            <div className="ce-medbay">
              <div className="ce-medbay-icon">🏥</div>
              <h2>You're in the Medbay</h2>
              <p>Bad night. You overdosed — the staff stabilized you, found you some clothes, and sent the bill to your tab.</p>
              <p className="ce-medbay-sub">All p.active effects cleared. Addiction unchanged. Recovery time remaining:</p>
              <p className="ce-medbay-timer">
                {p.subState
                  ? `${Math.max(0, Math.ceil(p.subState.in_medbay_until - Date.now() / 1000))}s`
                  : "checking…"}
              </p>
              {p.subState && p.subState.in_medbay_until <= Date.now() / 1000 && (
                <button className="ce-done" onClick={() => p.setInMedbay(false)}>Back on the Floor</button>
              )}
            </div>
          </div>
        )}

        {/* Chaos roll toast */}
        {p.chaosToast && (
          <div className="ce-chaos-toast">
            ⚠️ <b>CHAOS ROLL:</b> {p.chaosToast}
          </div>
        )}
    </>
  );
});
