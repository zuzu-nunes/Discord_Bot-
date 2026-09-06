import { useEffect, useMemo, useState } from "react";
import { getRadioStations, radioOff, radioTune, type MusicState, type RadioStation } from "../api";

/** Accent per game, mirroring GAME_COLOURS in cogs/radio.py. */
const GAME_ACCENT: Record<string, string> = {
  "GTA V": "#43b581",
  "GTA IV": "#e67e22",
  "Saints Row 2": "#9b59b6",
  "Saints Row: The Third": "#71368a",
  Custom: "#5865f2",
};

function accentFor(game?: string): string {
  return (game && GAME_ACCENT[game]) || GAME_ACCENT.Custom;
}

/** Station browser + tuner. Sits under the Music screen's transport controls;
 *  every action reports the fresh music state back so the parent stays in sync
 *  without waiting for its next poll. */
export function RadioPanel({
  state,
  onState,
  onMessage,
}: {
  state: MusicState | null;
  onState: (s: MusicState) => void;
  onMessage: (m: string) => void;
}) {
  const [stations, setStations] = useState<RadioStation[] | null>(null);
  const [games, setGames] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");

  const radio = state?.radio;
  const onAir = !!radio?.on_air;

  useEffect(() => {
    getRadioStations()
      .then((r) => { setStations(r.stations ?? []); setGames(r.games ?? []); })
      .catch(() => setStations([]));
  }, []);

  // Open the picker on first visit only when nothing is on the air — someone
  // already listening cares about the dial less than the current station.
  useEffect(() => { if (stations && !onAir) setOpen(true); }, [stations, onAir]);

  const grouped = useMemo(() => {
    const q = filter.trim().toLowerCase();
    const match = (s: RadioStation) =>
      !q || s.name.toLowerCase().includes(q) || s.genre.toLowerCase().includes(q) || s.game.toLowerCase().includes(q);
    const rows = (stations ?? []).filter(match);
    return games
      .map((game) => ({ game, items: rows.filter((s) => s.game === game) }))
      .filter((g) => g.items.length > 0);
  }, [stations, games, filter]);

  async function tune(station: RadioStation) {
    if (busy) return;
    setBusy(station.key);
    onMessage(`Tuning to ${station.name}…`);
    try {
      const res = await radioTune(station.key);
      if (!res.success) onMessage(res.reason ?? "Couldn't tune that station.");
      else {
        onMessage(res.already ? `Already tuned to ${res.station}.` : `📻 ${res.station}`);
        onState(res);
        setOpen(false);
      }
    } catch (e) {
      onMessage(String(e));
    } finally {
      setBusy("");
    }
  }

  async function off() {
    if (busy) return;
    setBusy("off");
    try {
      const res = await radioOff();
      if (!res.success) onMessage(res.reason ?? "Couldn't switch the radio off.");
      else { onMessage("📻 Radio off."); onState(res); setOpen(true); }
    } catch (e) {
      onMessage(String(e));
    } finally {
      setBusy("");
    }
  }

  const count = stations?.length ?? 0;

  return (
    <section className="radio-panel">
      <div className="mq-header">
        <h3 className="bank-h mq-h3">
          📻 Radio
          <span className="mq-count">{count} {count === 1 ? "station" : "stations"}</span>
          {onAir && (
            <span className="radio-live" style={{ ["--radio-accent" as string]: accentFor(radio?.game) }}>
              ON AIR
            </span>
          )}
        </h3>
        <div className="radio-head-actions">
          {onAir && (
            <button className="mq-btn" disabled={!!busy} onClick={() => void off()}>
              Switch off
            </button>
          )}
          <button className="mq-btn" onClick={() => setOpen((o) => !o)}>
            {open ? "Hide dial" : "Change station"}
          </button>
        </div>
      </div>

      {open && (
        <>
          <input
            className="radio-filter"
            placeholder="Filter stations — name, genre or game"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          {stations === null && <p className="muted">Loading stations…</p>}
          {stations !== null && grouped.length === 0 && (
            <p className="muted">{count === 0 ? "No stations available." : "No station matches that filter."}</p>
          )}
          {grouped.map(({ game, items }) => (
            <div className="radio-group" key={game}>
              <div className="radio-group-h" style={{ ["--radio-accent" as string]: accentFor(game) }}>{game}</div>
              <ul className="radio-list">
                {items.map((s) => {
                  const live = onAir && radio?.station_key === s.key;
                  return (
                    <li key={s.key}>
                      <button
                        className={`radio-card${live ? " radio-card-live" : ""}`}
                        style={{ ["--radio-accent" as string]: accentFor(s.game) }}
                        disabled={!!busy}
                        onClick={() => void tune(s)}
                        aria-current={live || undefined}
                      >
                        <span className="radio-card-name">{s.name}</span>
                        <span className="radio-card-genre">
                          {s.genre || (s.custom ? "Custom station" : "")}
                          {s.track_count ? ` · ${s.track_count} tracks` : ""}
                        </span>
                        <span className="radio-card-tag">
                          {busy === s.key ? "tuning…" : live ? "on air" : "tune in"}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
