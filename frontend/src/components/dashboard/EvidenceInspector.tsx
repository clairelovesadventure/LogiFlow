import { useEffect, useRef, type KeyboardEvent } from "react";
import type { Inspection } from "../../contracts/dashboard";
import { outcomeLabels } from "./outcomeLabels";
import styles from "./EvidenceInspector.module.css";

interface Props {
  item: Inspection;
  onDismiss: () => void;
}

export function EvidenceInspector({ item, onDismiss }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);

  const doneButton = useRef<HTMLButtonElement>(null);

  function wrapFocus(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key !== "Tab") return;
    const boundary = event.shiftKey ? closeButton : doneButton;
    if (event.target === boundary.current) {
      event.preventDefault();
      (event.shiftKey ? doneButton : closeButton).current?.focus();
    }
  }

  useEffect(() => {
    dialog.current?.showModal();
    closeButton.current?.focus();
  }, []);

  const submission = item.kind === "submission";
  const title = submission ? "Submission #" + item.record.id : item.finding.title;
  const details = submission ? [
    ["Message type", item.record.type],
    ["Source", item.record.source ?? "Unknown"],
    ["Received (UTC)", item.record.receivedUtc.slice(0, 19).replace("T", " ")],
    ["Original artifact ID", item.record.artifactId ?? "Unavailable"],
    ["Ingestion outcome", outcomeLabels[item.record.outcome]],
  ] : [
    ["Findings", item.finding.count],
    ["Counting scope", item.finding.unit],
  ];

  return (
    <dialog ref={dialog} aria-labelledby="inspector-title" aria-describedby="inspector-description"
      className={styles.drawer} onClose={onDismiss} onKeyDown={wrapFocus}
      onClick={event => { if (event.target === event.currentTarget) event.currentTarget.close(); }}>
      <div className={styles.body}>
        <header>
          <span>{submission ? "Submission evidence" : "Exception details"}</span>
          <button ref={closeButton} aria-label="Close inspector" onClick={() => dialog.current?.close()}>×</button>
        </header>
        <h2 id="inspector-title">{title}</h2>
        <p id="inspector-description">{submission ? item.record.evidence : item.finding.explanation}</p>
        <dl>
          {details.map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
          ))}
        </dl>
        <h3>Evidence limits</h3>
        <p>{submission ? item.record.limitation : item.finding.limitation}</p>
        <aside>Synthetic demonstration · Read only</aside>
        <button ref={doneButton} className={styles.done} onClick={() => dialog.current?.close()}>Done</button>
      </div>
    </dialog>
  );
}
