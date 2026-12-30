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
npm run typecheck
npm run lint
npm run test
npm run build
```

Check the production page at widths of 1440, 1024 and 390 CSS pixels. All three cards should align at the bottom with no horizontal scrolling. Preview a card with the pointer or Tab and leave it to restore the previous selection. Click, tap or press Enter or Space to pin it. With reduced motion enabled the summary should update without moving the card.

## Boundaries

The App Router page supplies a typed demonstration fixture to DashboardShell. The shell shares the selected layer with its navigation. LayerOverview owns transient previews. LayerCard renders a native button and LayerSummary displays one set of metrics. Selection resets to Silver on reload. CSS Modules use the shared tokens in src/styles.

Advisory candidate evaluations never count as verified relationships. Current published despatch facts exclude superseded history and do not imply receipt. The activity chart, exceptions, submissions inspector and API integration are outside this slice.

## Temporary lint compatibility pin

ESLint 9.39.5 is a development-only, end-of-life dependency. It receives no upstream support. The stable import, JSX accessibility and React plugins used by eslint-config-next 16.5.3 exclude ESLint 10 from their peer ranges. Version 9.39.5 satisfies the locked peer requirements. npm reports its deprecation and the transitive whatwg-encoding deprecation during installation.

Revisit this pin when a stable Next.js lint configuration and its plugins support a maintained ESLint major together. Obtain approval for the upgrade, regenerate the lockfile without dependency overrides, then verify a clean npm ci, npm ls eslint --all and the frontend checks above.
