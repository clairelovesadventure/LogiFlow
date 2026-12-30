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
  readonly activity: Readonly<Record<"days" | "weeks", readonly ActivityPeriod[]>>;
  readonly findings: readonly Finding[];
  readonly submissions: readonly DemoSubmission[];
  readonly layers: Readonly<Record<Layer, LayerContent>>;
}

export interface ActivityPeriod {
  readonly label: string;
  readonly period: string;
  readonly created: number;
  readonly duplicates: number;
  readonly other: number;
}

export interface Finding {
  readonly category: "reference" | "ambiguity" | "quantity" | "conflict";
  readonly title: string;
  readonly count: number;
  readonly unit: string;
  readonly explanation: string;
  readonly limitation: string;
}

export type MessageType = "T1" | "STATUS" | "ASN";
export type Outcome = "created" | "duplicate" | "validation_error" | "parse_error" | "conflict";

export interface DemoSubmission {
  readonly id: string;
  readonly source: string | null;
  readonly artifactId: string | null;
  readonly type: MessageType;
  readonly receivedUtc: string;
  readonly outcome: Outcome;
  readonly evidence: string;
  readonly limitation: string;
}

export type Inspection =
  | { kind: "submission"; record: DemoSubmission }
  | { kind: "finding"; finding: Finding };
