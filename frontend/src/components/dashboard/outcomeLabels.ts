import type { Outcome } from "../../contracts/dashboard";

export const outcomeLabels: Record<Outcome, string> = {
  created: "Created",
  duplicate: "Duplicate",
  validation_error: "Validation error",
  parse_error: "Parse error",
  conflict: "Conflict",
};
