"use client";

import { useState } from "react";
import type { DashboardDemo, Layer, Inspection } from "../../contracts/dashboard";
import { LayerOverview, useLayerSelection } from "../dashboard/LayerOverview";
import { IngestionActivity } from "../dashboard/IngestionActivity";
import { ExceptionsSummary } from "../dashboard/ExceptionsSummary";
import { RecentSubmissions } from "../dashboard/RecentSubmissions";
import { EvidenceInspector } from "../dashboard/EvidenceInspector";
import styles from "./DashboardShell.module.css";

const navigation = [
  ["bronze", "⇥", "Data ingestion"],
  ["silver", "◇", "Matching & DiTA"],
  ["gold", "▤", "Gold publication"],
] as const;

export function DashboardShell({ demo }: { demo: DashboardDemo }) {
  const selection = useLayerSelection();

  const [inspection, setInspection] = useState<{ item: Inspection; trigger: HTMLButtonElement } | null>(null);

  function inspect(item: Inspection, trigger: HTMLButtonElement) {
    setInspection({ item, trigger });
  }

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
          <a href="#exceptions"><span aria-hidden="true">!</span>Exceptions</a>
          <a href="#submissions"><span aria-hidden="true">≡</span>Submissions</a>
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
          <div className={styles.analytics}>
            <IngestionActivity activity={demo.activity} />
            <ExceptionsSummary findings={demo.findings} inspect={inspect} />
          </div>
          <RecentSubmissions submissions={demo.submissions} inspect={inspect} />
          <footer className={styles.footer}>
            <span>Card height represents processing stage only.</span>
            <span>Illustrative data · No live API requests</span>
          </footer>
        </div>
      </main>
      {inspection && (
        <EvidenceInspector item={inspection.item} onDismiss={() => {
          setInspection(null);
          inspection.trigger.focus();
        }} />
      )}
    </div>
  );
}
