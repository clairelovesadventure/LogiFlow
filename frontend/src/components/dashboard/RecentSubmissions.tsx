import { useState } from "react";
import type { DemoSubmission, Inspection } from "../../contracts/dashboard";
import { outcomeLabels } from "./outcomeLabels";
import styles from "./RecentSubmissions.module.css";

interface Props {
  submissions: readonly DemoSubmission[];
  inspect: (item: Inspection, trigger: HTMLButtonElement) => void;
}

export function RecentSubmissions({ submissions, inspect }: Props) {
  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const [outcome, setOutcome] = useState("");
  const term = query.trim().toLowerCase();
  const rows = submissions.filter(item =>
    (!type || item.type === type) &&
    (!outcome || item.outcome === outcome) &&
    (item.id.includes(term) || item.source?.toLowerCase().includes(term))
  );

  return (
    <section id="submissions" aria-labelledby="submissions-title" className={styles.submissions}>
      <header>
        <div>
          <h2 id="submissions-title">Recent submissions</h2>
          <p>Inspect a sample of source messages and their ingestion outcomes.</p>
        </div>
        <div className={styles.filters}>
          <input type="search" aria-label="Search submissions" placeholder="Search ID or source…"
            value={query} onChange={event => setQuery(event.target.value)} />
          <select aria-label="Message type" value={type} onChange={event => setType(event.target.value)}>
            <option value="">All types</option>
            {["T1", "STATUS", "ASN"].map(key => <option key={key}>{key}</option>)}
          </select>
          <select aria-label="Outcome" value={outcome} onChange={event => setOutcome(event.target.value)}>
            <option value="">All outcomes</option>
            {Object.entries(outcomeLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </div>
      </header>
      <div className={styles.tableWrap} role="group" aria-label="Scrollable submissions" tabIndex={0}>
        <table aria-labelledby="submissions-title">
          <thead><tr>
            {["Submission", "Message type", "Source", "Received (UTC)", "Outcome"].map(label =>
              <th key={label} scope="col">{label}</th>)}
          </tr></thead>
          <tbody>
            {rows.map(record => (
              <tr key={record.id}>
                <td>
                  <button className={styles.record} aria-haspopup="dialog"
                    onClick={event => inspect({ kind: "submission", record }, event.currentTarget)}>
                    #{record.id}
                  </button>
                </td>
                <td>{record.type}</td>
                <td>{record.source ?? "Unknown"}</td>
                <td><time dateTime={record.receivedUtc}>
                  {record.receivedUtc.slice(0, 19).replace("T", " ")}
                </time></td>
                <td><span className={styles.outcome} data-outcome={record.outcome}>
                  {outcomeLabels[record.outcome]}
                </span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p className={styles.empty}>No matching sample submissions.</p>}
      <footer>
        <span role="status">{rows.length} of {submissions.length} sample submissions</span>
        <button onClick={() => { setQuery(""); setType(""); setOutcome(""); }}>Clear filters</button>
      </footer>
    </section>
  );
}
