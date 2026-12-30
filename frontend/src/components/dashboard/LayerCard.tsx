import { useRef } from "react";
import type { Layer, LayerContent } from "../../contracts/dashboard";
import styles from "./LayerCard.module.css";

interface Props {
  layer: Layer;
  content: LayerContent;
  selected: boolean;
  onHover: (layer: Layer | null) => void;
  onKeyboardFocus: (layer: Layer | null) => void;
  onSelect: () => void;
}

export function LayerCard({ layer, content, selected, onHover, onKeyboardFocus, onSelect }: Props) {
  // Native mouse focus fires between pointerdown and pointerup.
  const pointerDown = useRef(false);

  return (
    <button
      className={styles.slot}
      aria-pressed={selected}
      aria-controls="layer-detail"
      aria-label={layer + " " + content.title}
      aria-describedby={layer + "-measure"}
      onPointerEnter={event => { if (event.pointerType !== "touch") onHover(layer); }}
      onPointerDown={() => { pointerDown.current = true; }}
      onPointerUp={() => { pointerDown.current = false; }}
      onPointerLeave={event => {
        pointerDown.current = false;
        if (event.pointerType !== "touch") onHover(null);
      }}
      onPointerCancel={event => {
        pointerDown.current = false;
        if (event.pointerType !== "touch") onHover(null);
      }}
      onFocus={() => { if (!pointerDown.current) onKeyboardFocus(layer); }}
      onBlur={() => onKeyboardFocus(null)}
      onClick={onSelect}
    >
      <span className={styles.stage + " " + styles[layer]}>
        <span>
          <span className={styles.layer}>{layer}<span aria-hidden="true">↗</span></span>
          <span className={styles.title}>{content.title}</span>
        </span>
        <span id={layer + "-measure"}>
          <span className={styles.value}>{content.value}</span>{" "}
          <span className={styles.measure}>{content.measure}</span>{" "}
          <span className={styles.note}>{content.note}</span>
        </span>
      </span>
    </button>
  );
}
