import type { Finding, Inspection } from "../../contracts/dashboard";
import styles from "./ExceptionsSummary.module.css";

interface Props {
  findings: readonly Finding[];
  inspect: (item: Inspection, trigger: HTMLButtonElement) => void;
}

const symbols = { reference: "↗", ambiguity: "≈", quantity: "?", conflict: "!" };

export function ExceptionsSummary({ findings, inspect }: Props) {
  return (
    <section id="exceptions" className={styles.exceptions} aria-labelledby="exceptions-title">
      <header>
        <div>
          <h2 id="exceptions-title">Exceptions</h2>
          <p>Evidence-based findings</p>
        </div>
        <span>Needs attention</span>
      </header>
      <h3>{findings.reduce((sum, item) => sum + item.count, 0)} findings</h3>
      <p>One record can have multiple findings.</p>
      <div className={styles.list}>
        {findings.map(finding => (
          <button key={finding.category} aria-haspopup="dialog"
            onClick={event => inspect({ kind: "finding", finding }, event.currentTarget)}>
            <span aria-hidden="true">{symbols[finding.category]}</span>
            <span>{finding.title}</span>
            <strong>{finding.count}</strong>
            <span aria-hidden="true">›</span>
          </button>
        ))}
      </div>
    </section>
  );
}
