import { useState } from "react";
import type { DashboardDemo, Layer } from "../../contracts/dashboard";
import { LayerCard } from "./LayerCard";
import { LayerSummary } from "./LayerSummary";
import styles from "./LayerOverview.module.css";

// Both sidebar and card activations pin a layer and end any temporary previews.
export function useLayerSelection() {
  const [selected, setSelected] = useState<Layer>("silver");
  const [focused, setFocused] = useState<Layer | null>(null);
  const [hovered, setHovered] = useState<Layer | null>(null);

  function select(layer: Layer) {
    setSelected(layer);
    setHovered(null);
    setFocused(null);
  }

  return { selected, active: hovered ?? focused ?? selected, select, setHovered, setFocused };
}

interface Props {
  layers: DashboardDemo["layers"];
  selection: ReturnType<typeof useLayerSelection>;
}

export function LayerOverview({ layers, selection }: Props) {
  const { selected, active, select, setHovered, setFocused } = selection;

  return (
    <section aria-label="Data architecture" id="layers">
      <div className={styles.stages}>
        {(["bronze", "silver", "gold"] as const).map(layer => (
          <LayerCard
            key={layer}
            layer={layer}
            content={layers[layer]}
            selected={selected === layer}
            onHover={setHovered}
            onKeyboardFocus={setFocused}
            onSelect={() => select(layer)}
          />
        ))}
      </div>
      <LayerSummary layer={active} content={layers[active]} />
    </section>
  );
}
