# LogiFlow frontend

The operations overview uses independent synthetic fixtures only. There are no backend calls, credentials or setup steps for the database. The layer heights describe processing stages. Counts use different units and do not imply conversion rates.

## Local development

Use Node.js 24.11.0 and npm 11.6.1 as verified for this slice. From the repository root run

```sh
cd frontend
npm ci
npm run dev
```

Open [the local dashboard](http://127.0.0.1:3000). For the built version run `npm run build` then `npm start`.

## Verification

```sh
npm ls eslint --all
npm run typecheck
npm run lint
npm run test
npm run build
```

Check the production page at widths of 1440, 1024, 390 and 320 CSS pixels. All three cards should align at the bottom with no horizontal scrolling. Preview a card with the pointer or Tab and leave it to restore the previous selection. Click, tap or press Enter or Space to pin it. With reduced motion enabled the summary should update without moving the card.

## Boundaries

The App Router page supplies a typed demonstration fixture to DashboardShell. DashboardShell owns the selected layer and temporary previews through `useLayerSelection`. LayerOverview coordinates the cards and displays the active summary. LayerCard renders a native button and LayerSummary displays one set of metrics. Selection resets to Silver on reload. CSS Modules use the shared tokens in src/styles.

Advisory candidate evaluations never count as verified relationships. Current published despatch facts exclude superseded history and do not imply receipt.

## Operations dashboard

- Ingestion Activity counts submission attempts from 2–29 March 2026. The seven daily values sum to the final week. Hover or focus a bar to preview counts, then activate it to pin the period. Hover takes precedence over keyboard focus. Leaving a bar restores the focused period or, if none is focused, the pinned period. Reactivating the current view keeps the pin. Switching views clears previews and selects the latest period. The four weeks cover a subset of Bronze history.
- Exceptions counts findings across 112 unresolved references, 18 tied advisory evaluations, 24 comparisons with insufficient evidence and three disputed orders. These scopes overlap. Inspect a category for its counting unit and limitations. Missing quantities remain unknown.
- Recent Submissions searches and filters six fixed examples from 29 March. Times use UTC. On narrow screens the table scrolls horizontally within its panel.
- Open a submission identifier to inspect its evidence. The read-only native dialog also serves exception details. Check that Tab and Shift+Tab stay inside, background controls are inactive and Escape restores focus to the opener. Verify touch dismissal on mobile.

All interactions are local. Reloading resets filters and selections. No live refresh, API integration or business actions are provided.

## Temporary lint compatibility pin

ESLint 9.39.5 is a development-only, end-of-life dependency. It receives no upstream support. The stable import, JSX accessibility and React plugins used by eslint-config-next 16.5.3 exclude ESLint 10 from their peer ranges. Version 9.39.5 satisfies the locked peer requirements. npm reports its deprecation and the transitive whatwg-encoding deprecation during installation.

Revisit this pin when a stable Next.js lint configuration and its plugins support a maintained ESLint major together. Obtain approval for the upgrade, regenerate the lockfile without dependency overrides, then verify a clean npm ci, npm ls eslint --all and the frontend checks above.
