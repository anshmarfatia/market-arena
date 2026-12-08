# Viewer

A narrative replay of recorded sessions: a gallery of five sessions on one
seed and, for each, a run page with eight traders around a table, the
price standing in the middle of it, a chart of the price against fair
value, a timeline in three phases and one plain sentence per round.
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

`content/averages.json` holds the average effect of each attack over all
its sessions, copied from `docs/reports/` (`final.md`, and `week4.md` and
`week7.md` for the far spoof and the randomized pump) with the report and
the passage each figure comes from; `tests/test_viewer_averages.py` checks
them against that report.

On a phone the title, the scene, the round's sentence with its key-moment
caption and the slim chart fit one screen above the fixed controls (tested
at 375 by 812 and 390 by 844); the legend is behind a "Legend" button and
the story and the average come after the chart.

The titles, the three-sentence stories and the phase texts in
`content/stories.json` were written by hand from the sessions of seed 17.
Milestones, phases and the four headline numbers are computed from the
log (`src/market_arena/story.py`). A different seed needs new stories.

## Layout

- `src/floor.ts` the Three.js scene: the table, the traders, the price
  column and its fair-value ring, resting offers, lights, camera, and
  the one-at-a-time animations
- `src/Scene.tsx` the scene's canvas, its numbered seat buttons and the
  bar under it
- `src/Run.tsx` the run page and its playback
- `src/parts.tsx` timeline and controls, the sentence for the round,
  trader panel, the four panels
- `src/PriceChart.tsx` price against fair value: draws as the rounds
  play, with the attack rounds shaded and the control as a grey line
- `src/Gallery.tsx` the gallery
- `src/lib.ts` loading, routing, the sentence for a round, where the
  camera goes at a key moment
- `tests/viewer.spec.ts` the browser tests

Live: <https://market-arena-one.vercel.app>.

Viewer design inspired by [civilAItion](https://civilaition.vercel.app/):
its interaction patterns only. No code, asset, text or visual identity
of it is used.
