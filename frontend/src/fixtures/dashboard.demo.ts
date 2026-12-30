import type { ActivityPeriod, DashboardDemo } from "../contracts/dashboard";

const days = [
  { label: "Mon", period: "Mon 23 Mar", created: 62, duplicates: 3, other: 2 },
  { label: "Tue", period: "Tue 24 Mar", created: 79, duplicates: 4, other: 3 },
  { label: "Wed", period: "Wed 25 Mar", created: 71, duplicates: 4, other: 1 },
  { label: "Thu", period: "Thu 26 Mar", created: 91, duplicates: 5, other: 2 },
  { label: "Fri", period: "Fri 27 Mar", created: 80, duplicates: 4, other: 2 },
  { label: "Sat", period: "Sat 28 Mar", created: 40, duplicates: 2, other: 1 },
  { label: "Sun", period: "Sun 29 Mar", created: 44, duplicates: 3, other: 3 },
] as const satisfies readonly ActivityPeriod[];

const weeks = [
  { label: "W1", period: "2–8 Mar", created: 344, duplicates: 21, other: 16 },
  { label: "W2", period: "9–15 Mar", created: 441, duplicates: 24, other: 12 },
  { label: "W3", period: "16–22 Mar", created: 398, duplicates: 20, other: 19 },
  {
    label: "W4", period: "23–29 Mar",
    created: days.reduce((sum, day) => sum + day.created, 0),
    duplicates: days.reduce((sum, day) => sum + day.duplicates, 0),
    other: days.reduce((sum, day) => sum + day.other, 0),
  },
] as const satisfies readonly ActivityPeriod[];

// Hand-authored examples. The three layers count different kinds of evidence.
export const dashboardDemo = {
  source: "Synthetic demo data",
  activity: { days, weeks },
  findings: [
    {
      category: "reference", title: "Unresolved references", count: 112,
      unit: "STATUS references and ASN lines without a verified link",
      explanation: "Each reference is counted separately, even within the same submission.",
      limitation: "An unresolved reference may also have a tied candidate evaluation.",
    },
    {
      category: "ambiguity", title: "Ambiguous candidates", count: 18,
      unit: "Advisory evaluations with tied top scores",
      explanation: "Two or more candidates share first place. Display order cannot resolve a tie.",
      limitation: "Advisory candidates do not establish verified links or authorize publication.",
    },
    {
      category: "quantity", title: "Insufficient quantity evidence", count: 24,
      unit: "Reconciliation comparisons missing an observation",
      explanation: "A comparison needs evidence for both quantities in compatible units.",
      limitation: "A missing planned, promised or received quantity is unknown, never zero.",
    },
    {
      category: "conflict", title: "Cross-trip conflicts", count: 3,
      unit: "Orders referenced by more than one trip",
      explanation: "A disputed order is excluded from established trip membership.",
      limitation: "Independently verified order-level evidence remains valid even when trip ownership is disputed.",
    },
  ],
  submissions: [
    {
      id: "000076", type: "STATUS", source: "SYN-CARRIER", receivedUtc: "2026-03-29T14:38:12Z",
      outcome: "created", artifactId: "000052", evidence: "Transport event stored.",
      limitation: "Recording an event does not establish order links or confirm quantities received.",
    },
    {
      id: "000075", type: "ASN", source: "SYN-SUPPLIER", receivedUtc: "2026-03-29T14:31:06Z",
      outcome: "created", artifactId: "000051", evidence: "Despatch advice stored.",
      limitation: "Reported despatch does not confirm physical receipt or Gold publication.",
    },
    {
      id: "000074", type: "T1", source: "SYN-A", receivedUtc: "2026-03-29T14:26:17Z",
      outcome: "duplicate", artifactId: "000043", evidence: "A repeat submission was recorded.",
      limitation: "The replay did not create an additional canonical order.",
    },
    {
      id: "000073", type: "T1", source: "SYN-B", receivedUtc: "2026-03-29T14:21:55Z",
      outcome: "validation_error", artifactId: "000050", evidence: "Required plant code missing.",
      limitation: "The submission failed validation and did not create an order.",
    },
    {
      id: "000072", type: "STATUS", source: null, receivedUtc: "2026-03-29T14:15:29Z",
      outcome: "parse_error", artifactId: null, evidence: "The STATUS route received malformed JSON.",
      limitation: "The source could not be read. The sample provides no artifact identifier.",
    },
    {
      id: "000071", type: "ASN", source: "SYN-SUPPLIER", receivedUtc: "2026-03-29T14:02:48Z",
      outcome: "conflict", artifactId: "000048", evidence: "The same message identity carried different content.",
      limitation: "The conflicting submission did not replace the original business record.",
    },
  ],
  layers: {
    bronze: {
      title: "Ingestion",
      value: "2,340",
      measure: "Source submissions",
      note: "JSON & CSV · Original artifacts",
      summary: "Ingestion summary",
      state: "Original artifacts",
      description: "Each submission retains its original source evidence, including replays and invalid messages.",
      metrics: [["Created", "2,120"], ["Duplicates", "140"], ["Other outcomes", "80"]],
    },
    silver: {
      title: "Matching",
      value: "1,780",
      measure: "Verified relationships",
      note: "Exact decisions · Evidence",
      summary: "Relationship summary",
      state: "Evidence separated",
      description: "Verified links exclude unresolved references. Candidate evaluations are advisory only.",
      metrics: [["Verified links", "1,780"], ["Unresolved references", "112"], ["Candidate evaluations", "76"]],
    },
    gold: {
      title: "Publication",
      value: "1,402",
      measure: "Current published facts",
      note: "Verified despatch · Version history",
      summary: "Publication summary",
      state: "Versioned facts",
      description: "Current facts exclude stale evidence. A verified despatch does not confirm receipt.",
      metrics: [["Current facts", "1,402"], ["Superseded versions", "63"], ["Publication mode", "Explicit"]],
    },
  },
} as const satisfies DashboardDemo;
