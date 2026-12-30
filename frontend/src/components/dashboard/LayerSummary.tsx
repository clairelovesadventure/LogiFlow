import type { Layer, LayerContent } from "../../contracts/dashboard";
import styles from "./LayerSummary.module.css";

export function LayerSummary({ layer, content }: { layer: Layer; content: LayerContent }) {
  return (
    <div className={styles.panel} id="layer-detail" aria-live="polite" aria-atomic="true">
      <div className={styles.head}>
        <h2>{layer[0]?.toUpperCase()}{layer.slice(1)} · {content.summary}</h2>
        <span className={styles.state}>{content.state}</span>
      </div>
      <p className={styles.description}>{content.description}</p>
      <dl className={styles.metrics}>
        {content.metrics.map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
        ))}
      </dl>
      <p className={styles.hint}>Hover or focus to preview · Click, tap or press Enter to select.</p>
    </div>
  );
}
