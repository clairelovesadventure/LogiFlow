"use client";

import type { DashboardDemo, Layer } from "../../contracts/dashboard";
import { LayerOverview, useLayerSelection } from "../dashboard/LayerOverview";
import styles from "./DashboardShell.module.css";

const navigation = [
  ["bronze", "⇥", "Data ingestion"],
  ["silver", "◇", "Matching & DiTA"],
  ["gold", "▤", "Gold publication"],
] as const;

export function DashboardShell({ demo }: { demo: DashboardDemo }) {
  const selection = useLayerSelection();

  function navigate(layer: Layer) {
    selection.select(layer);
    document.getElementById("layers")?.scrollIntoView({ block: "nearest" });
  }

  return (
    <div className={styles.shell} id="home">
      <aside className={styles.sidebar}>
        <a href="#home" className={styles.identity}>
          <span className={styles.mark} aria-hidden="true"><i /></span>LogiFlow
        </a>
        <nav className={styles.nav} aria-label="Workspace">
          <div className={styles.label}>Operations</div>
          <a href="#home" aria-current="page"><span aria-hidden="true">▦</span>Overview</a>
          {navigation.map(([layer, icon, label]) => (
            <button key={layer} aria-controls="layer-detail" onClick={() => navigate(layer)}>
              <span aria-hidden="true">{icon}</span>{label}
            </button>
          ))}
        </nav>
        <div className={styles.workspace}>
          <strong>Synthetic workspace</strong>
          <small>Local demonstration</small>
        </div>
      </aside>
      <main className={styles.main}>
        <div className={styles.container}>
          <header className={styles.topbar}>
            <div className={styles.crumb}>Workspace &nbsp;/&nbsp; <strong>Operations overview</strong></div>
            <div className={styles.status}>{demo.source}</div>
          </header>
          <div className={styles.heading}>
            <h1>Operations overview</h1>
            <p>From source messages to traceable logistics facts.</p>
          </div>
          <LayerOverview layers={demo.layers} selection={selection} />
          <footer className={styles.footer}>
            <span>Card height represents processing stage only.</span>
            <span>Illustrative data · No live API requests</span>
          </footer>
        </div>
      </main>
    </div>
  );
}
