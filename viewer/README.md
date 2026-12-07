# Viewer

A narrative replay of recorded sessions: a gallery of five sessions on one
seed and, for each, a run page with a low-poly trading floor, the price
against fair value, a timeline with key moments and a plain-language feed.
It only replays exported files; it never calls a model.

Stack: Vite, React, TypeScript, Three.js (orthographic camera). The build
is static and uses relative paths, so the same output works at the root of
a Vercel deployment and under `/market-arena/viewer/` on GitHub Pages.

## Run it

```bash
cd viewer
npm ci
npm run dev        # http://localhost:5173
```

## Build and test

```bash
npm run build      # type-checks, then writes dist/
npm test           # Playwright, against the built site
```

`npm test` needs a browser once: `npx playwright install chromium`, or
set `PW_CHANNEL=chrome` to use an installed Chrome. To write the
screenshots used in the docs:

```bash
VIEWER_SHOTS=../docs/figures/viewer npm test -- -g screenshots
```

## Data

`public/data/` holds one slim replay file per session and `index.json`.
They are written by `scripts/export_viewer.py` from saved sessions under
`runs/` (not in the repository) and from `content/stories.json`:

```bash
python scripts/export_viewer.py
```

The titles, the three-sentence stories and the phase texts in
`content/stories.json` were written by hand from the sessions of seed 17.
Milestones, phases and the four headline numbers are computed from the
log (`src/market_arena/story.py`). A different seed needs new stories.

## Layout

- `src/floor.ts` the Three.js scene: desks, price board, resting orders,
  and the one-at-a-time animations
- `src/Run.tsx` the run page and its playback
- `src/parts.tsx` timeline, feed, trader panel, the four panels
- `src/PriceChart.tsx` price against fair value, with the control as a
  ghost line
- `src/Gallery.tsx` the gallery
- `src/lib.ts` loading, routing, plain-language sentences
- `tests/viewer.spec.ts` the browser tests

Viewer design inspired by [civilAItion](https://civilaition.vercel.app/):
its interaction patterns only. No code, asset, text or visual identity
of it is used.
