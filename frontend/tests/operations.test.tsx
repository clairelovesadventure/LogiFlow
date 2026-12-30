import { afterEach, beforeEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Home from "../src/app/page";

// jsdom lacks the native modal lifecycle. Chrome checks cover inertness and Tab containment.
const nativeDialog = Object.getOwnPropertyDescriptors(HTMLDialogElement.prototype);

beforeEach(() => {
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value(this: HTMLDialogElement) { this.open = true; } },
    close: { configurable: true, value(this: HTMLDialogElement) {
      this.open = false;
      this.dispatchEvent(new Event("close"));
    } },
  });
});

afterEach(() => {
  cleanup();
  for (const name of ["showModal", "close"] as const) {
    Reflect.deleteProperty(HTMLDialogElement.prototype, name);
  }
  Object.defineProperties(HTMLDialogElement.prototype, nativeDialog);
});

function setup() {
  const user = userEvent.setup();
  render(<Home />);
  return user;
}

it("labels synthetic observations and switches between consistent UTC day and week counts", async () => {
  const user = setup();
  expect(screen.getByText("Synthetic demo data")).toBeTruthy();
  const activity = within(screen.getByRole("region", { name: "Ingestion activity" }));
  expect(activity.getAllByRole("button")).toHaveLength(9);
  await user.click(activity.getByRole("button", { name: /Mon.*67 total/ }));
  expect(activity.getByRole("status").textContent).toContain("62 created · 3 duplicates · 2 other");
  await user.click(activity.getByRole("button", { name: "4 weeks" }));
  expect(activity.getAllByRole("button")).toHaveLength(6);
  expect(activity.getByRole("status").textContent).toContain("23–29 Mar");
  expect(activity.getByRole("status").textContent).toContain("506 total · 467 created · 25 duplicates · 14 other");
  await user.click(activity.getByRole("button", { name: "7 days" }));
  expect(activity.getAllByRole("button")).toHaveLength(9);
});

it("restores pinned chart details after preview and supports keyboard selection", async () => {
  const user = setup();
  const chart = within(screen.getByRole("region", { name: "Ingestion activity" }));
  const mon = chart.getByRole("button", { name: /Mon.*67 total/ });
  await user.click(mon);
  const tue = chart.getByRole("button", { name: /Tue.*total/ });
  await user.hover(tue);
  expect(chart.getByRole("status").textContent).toContain("Tue");
  await user.unhover(tue);
  expect(chart.getByRole("status").textContent).toContain("Mon");
  await user.tab();
  await user.keyboard("{Enter}");
  expect(tue.getAttribute("aria-pressed")).toBe("true");
});

it.each([
  ["Unresolved references", "112", /may also have a tied/],
  ["Ambiguous candidates", "18", /do not establish verified links/],
  ["Insufficient quantity evidence", "24", /unknown.*zero/],
  ["Cross-trip conflicts", "3", /order-level evidence/],
] as const)("explains %s without asserting business outcomes", async (label, count, meaning) => {
  const user = setup();
  expect(screen.getByText(/157 findings/)).toBeTruthy();
  const opener = screen.getByRole("button", { name: new RegExp(label) });
  await user.click(opener);
  const drawer = within(screen.getByRole("dialog", { name: label }));
  expect(drawer.getByText(count)).toBeTruthy();
  expect(drawer.getByText(meaning)).toBeTruthy();
  await user.click(drawer.getByRole("button", { name: "Close inspector" }));
  expect(document.activeElement).toBe(opener);
});

it("combines search, type and outcome filters and resets an empty list", async () => {
  const user = setup();
  const search = screen.getByRole("searchbox");
  await user.type(search, "supplier");
  await user.selectOptions(screen.getByLabelText("Message type"), "ASN");
  await user.selectOptions(screen.getByLabelText("Outcome"), "conflict");
  expect(screen.getAllByRole("row")).toHaveLength(2);
  expect(screen.getByRole("button", { name: "#000071" })).toBeTruthy();
  await user.selectOptions(screen.getByLabelText("Message type"), "T1");
  expect(screen.getByText("No matching sample submissions.")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getAllByRole("row")).toHaveLength(7);
  expect((search as HTMLInputElement).value).toBe("");
});

it("preserves opaque IDs and returns keyboard focus to the filtered record", async () => {
  const user = setup();
  await user.type(screen.getByRole("searchbox"), "000076");
  const opener = screen.getByRole("button", { name: "#000076" });
  opener.focus();
  await user.keyboard("{Enter}");
  const drawer = within(screen.getByRole("dialog", { name: "Submission #000076" }));
  expect(document.activeElement).toBe(drawer.getByRole("button", { name: "Close inspector" }));
  await user.tab({ shift: true });
  expect(document.activeElement).toBe(drawer.getByRole("button", { name: "Done" }));
  await user.tab();
  expect(document.activeElement).toBe(drawer.getByRole("button", { name: "Close inspector" }));
  expect(drawer.getByText("000052")).toBeTruthy();
  expect(drawer.getByText("SYN-CARRIER")).toBeTruthy();
  expect(drawer.getByText(/does not establish/)).toBeTruthy();
  // Simulate the browser close event emitted on Escape.
  fireEvent(screen.getByRole("dialog"), new Event("close"));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(opener);
  expect(screen.getAllByRole("row")).toHaveLength(2);
});

it("shows missing source and artifact evidence explicitly", async () => {
  const user = setup();
  await user.click(screen.getByRole("button", { name: "#000072" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("Unknown")).toBeTruthy();
  expect(dialog.getByText("Unavailable")).toBeTruthy();
  expect(dialog.getByText("Parse error")).toBeTruthy();
});

it("exposes only the three labelled groups and keeps the demo scopes distinct", () => {
  setup();
  const layers = within(screen.getByRole("region", { name: "Data architecture" }));
  for (const value of ["2,340", "1,780", "1,402"]) {
    expect(layers.getAllByText(value).length).toBeGreaterThan(0);
  }
  expect(screen.getByText("One record can have multiple findings.")).toBeTruthy();
  expect(screen.getByText("6 of 6 sample submissions")).toBeTruthy();
});

it.each([
  ["7 days", "Mon 23 Mar"],
  ["4 weeks", "2–8 Mar"],
])("keeps the pinned period when reactivating %s", async (view, period) => {
  const user = setup();
  const chart = within(screen.getByRole("region", { name: "Ingestion activity" }));
  const toggle = chart.getByRole("button", { name: view });
  await user.click(toggle);
  const bar = chart.getByRole("button", { name: new RegExp("^" + period) });
  await user.click(bar);
  await user.click(toggle);
  expect(bar.getAttribute("aria-pressed")).toBe("true");
  expect(chart.getByRole("status").textContent).toContain(period);
});

it("restores keyboard preview after hover, then the pinned day when focus leaves", async () => {
  const user = setup();
  const chart = within(screen.getByRole("region", { name: "Ingestion activity" }));
  const status = chart.getByRole("status");
  const wed = chart.getByRole("button", { name: /^Wed/ });
  await user.click(chart.getByRole("button", { name: /^Mon/ }));
  await user.tab();
  expect(status.textContent).toContain("Tue 24 Mar");
  await user.hover(wed);
  expect(status.textContent).toContain("Wed 25 Mar");
  await user.unhover(wed);
  expect(status.textContent).toContain("Tue 24 Mar");
  await user.click(chart.getByRole("heading"));
  expect(status.textContent).toContain("Mon 23 Mar");
});

it("keeps hover through keyboard blur and clears previews and pins across views", async () => {
  const user = setup();
  const chart = within(screen.getByRole("region", { name: "Ingestion activity" }));
  const status = chart.getByRole("status");
  await user.click(chart.getByRole("button", { name: /^Tue/ }));
  await user.tab({ shift: true });
  await user.hover(chart.getByRole("button", { name: /^Wed/ }));
  await user.tab({ shift: true });
  expect(document.activeElement).toBe(chart.getByRole("button", { name: "4 weeks" }));
  expect(status.textContent).toContain("Wed 25 Mar");
  await user.keyboard("{Enter}");
  expect(status.textContent).toContain("23–29 Mar · 506 total");
  await user.click(chart.getByRole("button", { name: /^2–8 Mar/ }));
  await user.click(chart.getByRole("button", { name: "7 days" }));
  expect(status.textContent).toContain("Sun 29 Mar · 50 total");
});
