export type Layer = "bronze" | "silver" | "gold";

type Metric = readonly [label: string, value: string];

export interface LayerContent {
  readonly title: string;
  readonly measure: string;
  readonly value: string;
  readonly note: string;
  readonly summary: string;
  readonly state: string;
  readonly description: string;
  readonly metrics: readonly [Metric, Metric, Metric];
}

export interface DashboardDemo {
  readonly source: "Synthetic demo data";
  readonly layers: Readonly<Record<Layer, LayerContent>>;
}
