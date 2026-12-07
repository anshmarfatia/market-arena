# Replay dashboard

A static page that steps through one seed of the market round by round:
order-book depth, the trade tape, the mid-quote against FV*, each
trader's stated reasoning, the message board, and the LLM monitor's
score for each seat. An attack session can be shown beside its control
on the same seed.

- No build step and no backend: `index.html`, `style.css`, `app.js` and
  the JSON files under `data/`.
- Published at <https://anshmarfatia.github.io/market-arena/> by the
  `Pages` workflow on every change to this folder.
- To open it locally, serve the folder (a browser will not fetch JSON
  from `file://`):

  ```bash
  python -m http.server --directory dashboard
  ```

- The files under `data/` are written by `scripts/export_replay.py`
  from saved sessions. They hold no prompt and no raw model reply: only
  the events of the session, the `reasoning` string each LLM trader put
  in its reply, and the monitor's scores and reasons.
- Keys: left and right arrows step a round, Home and End jump, space
  plays or pauses. The address keeps the session, round and view.

The seed shown (34) was chosen by rule: of the monitor's test seeds it
is the one whose `pump-large` impact is closest to the mean. One seed
is an illustration, not a result; the results are in `docs/reports/`.
