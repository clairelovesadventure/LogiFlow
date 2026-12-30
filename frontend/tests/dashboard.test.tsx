import { afterEach, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Home from "../src/app/page";

afterEach(cleanup);

function setup() {
  const user = userEvent.setup();
  render(<Home />);
  const layers = within(screen.getByRole("region", { name: "Data architecture" }));
  return {
    user,
    bronze: layers.getByRole("button", { name: /bronze ingestion/i }),
    silver: layers.getByRole("button", { name: /silver matching/i }),
    gold: layers.getByRole("button", { name: /gold publication/i }),
  };
}

function checkSummary(title: string) {
  expect(within(screen.getByRole("region", { name: "Data architecture" })).getByRole("heading", { level: 2 }).textContent).toBe(title);
}

it("labels synthetic data and separates advisory evaluations from verified links", () => {
  const { silver } = setup();
  expect(screen.getByText("Synthetic demo data")).toBeTruthy();
  expect(silver.getAttribute("aria-pressed")).toBe("true");
  checkSummary("Silver · Relationship summary");
  expect(screen.getByText(/advisory only/)).toBeTruthy();
  expect(screen.getByText("Candidate evaluations").nextElementSibling?.textContent).toBe("76");
  expect(screen.getByText("Verified links").nextElementSibling?.textContent).toBe("1,780");
});

it("previews without losing the clicked selection", async () => {
  const { user, bronze, gold } = setup();
  await user.click(gold);
  await user.hover(bronze);
  checkSummary("Bronze · Ingestion summary");
  expect(gold.getAttribute("aria-pressed")).toBe("true");
  await user.unhover(bronze);
  checkSummary("Gold · Publication summary");
  expect(screen.getByText(/does not confirm receipt/)).toBeTruthy();
  expect(screen.queryByText("Candidate evaluations")).toBeNull();
});

it("previews on focus, restores on blur and selects with Space or Enter", async () => {
  const { user, bronze, silver, gold } = setup();
  screen.getByRole("link", { name: "Submissions" }).focus();
  await user.tab();
  expect(document.activeElement).toBe(bronze);
  checkSummary("Bronze · Ingestion summary");
  expect(silver.getAttribute("aria-pressed")).toBe("true");
  await user.keyboard(" ");
  expect(bronze.getAttribute("aria-pressed")).toBe("true");
  await user.tab();
  checkSummary("Silver · Relationship summary");
  await user.tab();
  await user.tab();
  checkSummary("Bronze · Ingestion summary");
  await user.tab({ shift: true });
  await user.keyboard("{Enter}");
  expect(gold.getAttribute("aria-pressed")).toBe("true");
  expect(bronze.getAttribute("aria-pressed")).toBe("false");
});

it("keeps a touch selection after release", async () => {
  const { user, bronze } = setup();
  await user.pointer({ keys: "[TouchA]", target: bronze });
  checkSummary("Bronze · Ingestion summary");
  expect(bronze.getAttribute("aria-pressed")).toBe("true");
});

it("uses working sidebar controls to select layers", async () => {
  const { user, gold } = setup();
  const region = screen.getByRole("region", { name: "Data architecture" });
  region.scrollIntoView = vi.fn();
  await user.click(screen.getByRole("button", { name: "Gold publication" }));
  expect(region.scrollIntoView).toHaveBeenCalledOnce();
  expect(gold.getAttribute("aria-pressed")).toBe("true");
  checkSummary("Gold · Publication summary");
});

it("restores keyboard focus after hover ends, then the pinned layer after blur", async () => {
  const { user, bronze, gold } = setup();
  screen.getByRole("link", { name: "Submissions" }).focus();
  await user.tab();
  await user.hover(gold);
  checkSummary("Gold · Publication summary");
  expect(document.activeElement).toBe(bronze);
  await user.unhover(gold);
  checkSummary("Bronze · Ingestion summary");
  await user.tab({ shift: true });
  checkSummary("Silver · Relationship summary");
});

it("retains a pointer preview when keyboard focus leaves the cards", async () => {
  const { user, gold } = setup();
  screen.getByRole("link", { name: "Submissions" }).focus();
  await user.tab();
  await user.hover(gold);
  await user.tab({ shift: true });
  checkSummary("Gold · Publication summary");
  await user.unhover(gold);
  checkSummary("Silver · Relationship summary");
});

it("keeps exactly one clicked selection through repeated previews", async () => {
  const { user, bronze, silver, gold } = setup();
  await user.click(bronze);
  for (const card of [silver, gold, silver]) {
    await user.hover(card);
    expect(within(screen.getByRole("region", { name: "Data architecture" })).getAllByRole("button", { pressed: true })).toEqual([bronze]);
    await user.unhover(card);
    checkSummary("Bronze · Ingestion summary");
  }
  await user.click(gold);
  await user.unhover(gold);
  expect(within(screen.getByRole("region", { name: "Data architecture" })).getAllByRole("button", { pressed: true })).toEqual([gold]);
  checkSummary("Gold · Publication summary");
});

it("lets keyboard activation in the sidebar replace a pointer preview", async () => {
  const { user, bronze } = setup();
  screen.getByRole("region", { name: "Data architecture" }).scrollIntoView = vi.fn();
  screen.getByRole("button", { name: "Gold publication" }).focus();
  await user.hover(bronze);
  checkSummary("Bronze · Ingestion summary");
  await user.keyboard("{Enter}");
  checkSummary("Gold · Publication summary");
  await user.unhover(bronze);
  checkSummary("Gold · Publication summary");
});

it("does not clear another pointer's preview when a touch is cancelled", async () => {
  const { user, bronze, silver, gold } = setup();
  await user.hover(bronze);
  fireEvent.pointerEnter(gold, { pointerType: "touch" });
  fireEvent.pointerCancel(gold, { pointerType: "touch" });
  checkSummary("Bronze · Ingestion summary");
  expect(silver.getAttribute("aria-pressed")).toBe("true");
});

it("disables card movement and transitions for reduced motion", () => {
  // jsdom parses media rules but cannot emulate the OS setting. Also check computed styles in Chrome.
  const style = document.createElement("style");
  style.textContent = readFileSync("src/components/dashboard/LayerCard.module.css", "utf8");
  document.head.append(style);
  try {
    const media = Array.from(style.sheet!.cssRules).find(
      (rule): rule is CSSMediaRule => rule instanceof CSSMediaRule &&
        rule.conditionText.replaceAll(" ", "") === "(prefers-reduced-motion:reduce)"
    );
    expect(media).toBeDefined();
    for (const state of [":hover", ":focus-visible"]) {
      const rule = Array.from(media!.cssRules).find(
        (r): r is CSSStyleRule => r instanceof CSSStyleRule && r.selectorText.includes(state)
      );
      expect(rule?.style.transform).toBe("none");
      expect(rule?.style.transition).toBe("none");
    }
  } finally {
    style.remove();
  }
});
