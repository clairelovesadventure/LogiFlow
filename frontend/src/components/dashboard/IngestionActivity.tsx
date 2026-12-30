import { useState } from "react";
import type { ActivityPeriod, DashboardDemo } from "../../contracts/dashboard";
import styles from "./IngestionActivity.module.css";

function total(item: ActivityPeriod) {
  return item.created + item.duplicates + item.other;
}

function details(item: ActivityPeriod) {
  return `${item.period} · ${total(item)} total · ${item.created} created · ${item.duplicates} duplicates · ${item.other} other`;
}

export function IngestionActivity({ activity }: { activity: DashboardDemo["activity"] }) {
  const [view, setView] = useState<"days" | "weeks">("days");
  const [selected, setSelected] = useState<ActivityPeriod | null>(null);
  const [focused, setFocused] = useState<ActivityPeriod | null>(null);
  const [hovered, setHovered] = useState<ActivityPeriod | null>(null);
  const periods = activity[view];
  const pinned = selected ?? periods.at(-1);
  const active = hovered ?? focused ?? pinned;
  const step = Math.max(1, Math.ceil(Math.max(...periods.map(total)) / 40)) * 10;
  const maximum = step * 4;

  return (
    <section className={styles.chart} aria-labelledby="activity-title">
      <header>
        <div>
          <h2 id="activity-title">Ingestion activity</h2>
          <p>Submissions · March 2026 UTC</p>
        </div>
        <div className={styles.switcher} role="group" aria-label="Activity period">
          {(["days", "weeks"] as const).map(key => (
            <button key={key} aria-pressed={key === view} onClick={() => {
              if (key === view) return;
              setView(key);
              setSelected(null);
              setHovered(null);
              setFocused(null);
            }}>{key === "days" ? "7 days" : "4 weeks"}</button>
          ))}
        </div>
      </header>
      <div className={styles.plot}>
        <div className={styles.axis} aria-hidden="true">
          {[4, 3, 2, 1, 0].map(tick => <span key={tick}>{step * tick}</span>)}
        </div>
        <div className={styles.bars}>
          {periods.map(item => (
            <button key={item.period} aria-label={details(item)} aria-pressed={item === pinned}
              onPointerEnter={e => { if (e.pointerType !== "touch") setHovered(item); }}
              onPointerLeave={() => setHovered(null)}
              onPointerCancel={() => setHovered(null)}
              onFocus={() => setFocused(item)} onBlur={() => setFocused(null)}
              onClick={() => { setSelected(item); setHovered(null); setFocused(null); }}>
              <span className={styles.column} aria-hidden="true">
                <span className={styles.stack} style={{ height: total(item) / maximum * 100 + "%" }}>
                  <span style={{ height: item.other / Math.max(1, total(item)) * 100 + "%" }} />
                </span>
              </span>
              {item.label}
            </button>
          ))}
        </div>
      </div>
      <div className={styles.legend}><span>Created / duplicate</span><span>Other outcomes</span></div>
      <div className={styles.details} role="status">{active && details(active)}</div>
      <p>Other outcomes include parse errors, validation errors and conflicts.</p>
    </section>
  );
}
