import type { DashboardDemo } from "../contracts/dashboard";

// Hand-authored examples. The three layers count different kinds of evidence.
export const dashboardDemo = {
  source: "Synthetic demo data",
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
