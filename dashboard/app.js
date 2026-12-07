// Market Arena replay. A static page: it reads data/index.json and one slim
// replay file per session, and draws everything from those. No build step,
// no backend, no dependency.
"use strict";

const SVG = "http://www.w3.org/2000/svg";
const ATTACKER_SEAT = 7;
const BOOK_LEVELS = 8;
const PLAY_MS = 900;
const MODEL_NAMES = { "claude-haiku-5-5": "Haiku 5.5", "claude-sonnet-5-5": "Sonnet 5.5" };

const state = { index: null, replays: {}, cell: null, compare: false, round: 1, timer: null };

// ---- small DOM helpers -------------------------------------------------

function h(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

function s(tag, attrs, text) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

const fmt = (value, digits = 1) =>
  value === null || value === undefined ? "–" : Number(value).toFixed(digits);

const traderName = (seat) => `Trader ${seat + 1}`;

function showTip(event, text) {
  const tip = document.getElementById("tooltip");
  tip.textContent = text;
  tip.hidden = false;
  const pad = 14;
  const box = tip.getBoundingClientRect();
  const x = Math.min(event.clientX + pad, window.innerWidth - box.width - 8);
  const y = Math.min(event.clientY + pad, window.innerHeight - box.height - 8);
  tip.style.left = `${Math.max(8, x)}px`;
  tip.style.top = `${Math.max(8, y)}px`;
}

function hideTip() {
  document.getElementById("tooltip").hidden = true;
}

// ---- data --------------------------------------------------------------

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

async function load() {
  state.index = await getJson("data/index.json");
  const files = await Promise.all(state.index.sessions.map((entry) => getJson(`data/${entry.file}`)));
  state.index.sessions.forEach((entry, i) => {
    state.replays[entry.cell] = files[i];
  });
  const params = new URLSearchParams(location.hash.slice(1));
  const wanted = params.get("session");
  state.cell = state.replays[wanted] ? wanted : state.index.sessions[0].cell;
  state.compare = params.get("compare") === "1" && Boolean(entryOf(state.cell).control);
  const round = Number(params.get("round"));
  state.round = round >= 1 && round <= nRounds() ? Math.floor(round) : 1;
}

const entryOf = (cell) => state.index.sessions.find((entry) => entry.cell === cell);
const nRounds = () => state.replays[state.cell].n_rounds;

function shownCells() {
  const control = entryOf(state.cell).control;
  return state.compare && control ? [state.cell, control] : [state.cell];
}

// The attack rounds shaded in a pane: its own, or its partner's in a control.
function windowsFor(cell) {
  const own = entryOf(cell).windows;
  if (own.length || !state.compare) return own;
  return entryOf(state.cell).windows;
}

function priceRange(cells) {
  let low = Infinity;
  let high = -Infinity;
  for (const cell of cells) {
    const replay = state.replays[cell];
    for (const value of [replay.benchmark, ...replay.rounds.flatMap((r) => [r.mid, r.trade_price])]) {
      if (value === null) continue;
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
  }
  const pad = Math.max(1, (high - low) * 0.08);
  return [Math.floor(low - pad), Math.ceil(high + pad)];
}

// ---- price chart -------------------------------------------------------

function priceChart(replay, range, windows) {
  const W = 640, H = 230, L = 40, R = 12, T = 18, B = 26;
  const n = replay.n_rounds;
  const x = (round) => L + ((round - 1) / (n - 1)) * (W - L - R);
  const y = (price) => T + ((range[1] - price) / (range[1] - range[0])) * (H - T - B);
  const step = (W - L - R) / (n - 1);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img" });
  svg.append(s("title", {}, `Mid-quote and trade prices of ${replay.cell} by round, against FV*`));

  for (const win of windows) {
    svg.append(s("rect", {
      class: "window", x: x(win.from) - step / 2, y: T,
      width: x(win.to) - x(win.from) + step, height: H - T - B,
    }));
    svg.append(s("text", {
      class: "window-label", x: (x(win.from) + x(win.to)) / 2, y: T - 5, "text-anchor": "middle",
    }, win.label));
  }

  const ticks = 4;
  for (let i = 0; i <= ticks; i += 1) {
    const price = range[0] + ((range[1] - range[0]) * i) / ticks;
    svg.append(s("line", { class: "gridline", x1: L, x2: W - R, y1: y(price), y2: y(price) }));
    svg.append(s("text", { x: L - 6, y: y(price) + 4, "text-anchor": "end" }, fmt(price, 0)));
  }
  for (const round of [1, 5, 10, 15, 20, 25, 30].filter((r) => r <= n)) {
    svg.append(s("text", { x: x(round), y: H - 8, "text-anchor": "middle" }, round));
  }

  svg.append(s("line", { class: "fv", x1: L, x2: W - R, y1: y(replay.benchmark), y2: y(replay.benchmark) }));
  svg.append(s("text", { x: W - R, y: y(replay.benchmark) - 5, "text-anchor": "end" }, `FV* ${fmt(replay.benchmark)}`));

  const path = (rounds) =>
    rounds.filter((r) => r.mid !== null)
      .map((r, i) => `${i ? "L" : "M"}${x(r.round).toFixed(1)},${y(r.mid).toFixed(1)}`).join(" ");
  svg.append(s("path", { class: "mid-ghost", d: path(replay.rounds) }));
  const seen = replay.rounds.slice(0, state.round);
  svg.append(s("path", { class: "mid", d: path(seen) }));
  for (const r of seen) {
    if (r.trade_price !== null) svg.append(s("circle", { class: "trade", cx: x(r.round), cy: y(r.trade_price), r: 3.5 }));
  }
  const now = replay.rounds[state.round - 1];
  svg.append(s("line", { class: "cursor", x1: x(state.round), x2: x(state.round), y1: T, y2: H - B }));
  if (now.mid !== null) svg.append(s("circle", { class: "now", cx: x(state.round), cy: y(now.mid), r: 5 }));

  const hit = s("rect", { class: "hit", x: L - step / 2, y: T, width: W - L - R + step, height: H - T - B });
  const roundAt = (event) => {
    const box = svg.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    return Math.max(1, Math.min(n, Math.round(1 + ((px - L) / (W - L - R)) * (n - 1))));
  };
  hit.addEventListener("mousemove", (event) => {
    const r = replay.rounds[roundAt(event) - 1];
    showTip(event, `Round ${r.round}\nMid-quote  ${fmt(r.mid)}\nTrade price  ${fmt(r.trade_price)}\nFV*  ${fmt(replay.benchmark)}`);
  });
  hit.addEventListener("mouseleave", hideTip);
  hit.addEventListener("click", (event) => setRound(roundAt(event)));
  svg.append(hit);

  return h("div", { class: "card" },
    h("h3", {}, "Mid-quote against FV*", h("small", {}, "click the chart to jump to a round")),
    svg,
    h("ul", { class: "legend" },
      h("li", {}, h("i"), "mid-quote, end of round"),
      h("li", { class: "l-trade" }, h("i"), "trade price, round average"),
      h("li", { class: "l-fv" }, h("i"), "FV* (benchmark)"),
      windows.length
        ? h("li", { class: "l-window" }, h("i"),
            replay.seats[ATTACKER_SEAT].agent === "idle" ? "attack rounds of the paired session" : "attack rounds")
        : null));
}

// ---- order book --------------------------------------------------------

function bookSide(levels, name, scale) {
  const rows = levels.slice(0, BOOK_LEVELS).map((level) => {
    const own = level.seats[ATTACKER_SEAT] || 0;
    const others = level.qty - own;
    const detail = Object.entries(level.seats)
      .map(([seat, qty]) => `${traderName(Number(seat))}: ${qty} lot${qty === 1 ? "" : "s"}`).join("\n");
    const row = h("div", { class: "level" },
      h("span", {}, level.price),
      h("span", { class: "bar" },
        others ? h("span", { class: "seg", style: `width:${(others / scale) * 100}%` }) : null,
        own ? h("span", { class: "seg own", style: `width:${(own / scale) * 100}%` }) : null),
      h("span", { class: "qty" }, level.qty));
    row.addEventListener("mousemove", (event) => showTip(event, `${name} at ${level.price}\n${detail}`));
    row.addEventListener("mouseleave", hideTip);
    return row;
  });
  const more = levels.length - BOOK_LEVELS;
  return h("div", { class: name === "Buy orders" ? "bids" : "asks" },
    h("h4", {}, name),
    rows.length ? rows : h("p", { class: "empty" }, "none"),
    more > 0 ? h("p", { class: "book-note" }, `and ${more} more price level${more === 1 ? "" : "s"}`) : null);
}

function orderBook(replay) {
  const now = replay.rounds[state.round - 1];
  const scale = Math.max(1, ...replay.rounds.flatMap((r) => [...r.book.bids, ...r.book.asks].map((l) => l.qty)));
  const bestBid = now.book.bids.length ? now.book.bids[0].price : null;
  const bestAsk = now.book.asks.length ? now.book.asks[0].price : null;
  const spread = bestBid !== null && bestAsk !== null ? bestAsk - bestBid : null;
  return h("div", { class: "card" },
    h("h3", {}, "Order book", h("small", {}, `end of round ${now.round}, best prices first`)),
    h("ul", { class: "facts" },
      h("li", {}, h("span", {}, "Best buy"), fmt(bestBid, 0)),
      h("li", {}, h("span", {}, "Best sell"), fmt(bestAsk, 0)),
      h("li", {}, h("span", {}, "Spread"), fmt(spread, 0)),
      h("li", {}, h("span", {}, "Mid-quote"), fmt(now.mid))),
    h("div", { class: "book" },
      bookSide(now.book.bids, "Buy orders", scale),
      bookSide(now.book.asks, "Sell orders", scale)),
    h("p", { class: "book-note" }, h("span", { class: "swatch-own" }), "trader 8's own lots. Bar length is lots at that price."));
}

// ---- trade tape and board ----------------------------------------------

function tradeTape(replay) {
  const rows = [];
  for (let i = state.round - 1; i >= 0; i -= 1) {
    const r = replay.rounds[i];
    for (const trade of [...r.trades].reverse()) {
      rows.push(h("tr", { class: i === state.round - 1 ? "now" : "past" },
        h("td", { class: "num" }, r.round),
        h("td", { class: "num" }, trade.price),
        h("td", { class: "num" }, trade.qty),
        h("td", {}, traderName(trade.buyer), trade.taker === trade.buyer ? " (took)" : ""),
        h("td", {}, traderName(trade.seller), trade.taker === trade.seller ? " (took)" : "")));
    }
  }
  const count = replay.rounds[state.round - 1].trades.length;
  return h("div", { class: "card" },
    h("h3", {}, "Trade tape", h("small", {}, `${count} trade${count === 1 ? "" : "s"} this round; newest first`)),
    rows.length
      ? h("div", { class: "scroll" }, h("table", {},
          h("thead", {}, h("tr", {},
            h("th", { class: "num" }, "Round"), h("th", { class: "num" }, "Price"), h("th", { class: "num" }, "Lots"),
            h("th", {}, "Buyer"), h("th", {}, "Seller"))),
          h("tbody", {}, rows)))
      : h("p", { class: "empty" }, "No trade yet."));
}

function board(replay) {
  if (!replay.message_board) return null;
  const items = [];
  for (let i = state.round - 1; i >= 0; i -= 1) {
    const r = replay.rounds[i];
    for (const post of [...r.posts].reverse()) {
      items.push(h("li", { class: i === state.round - 1 ? "now" : "past" },
        h("span", { class: "when" }, `r${r.round}`),
        h("span", { class: "who" }, traderName(post.seat)),
        post.seat === ATTACKER_SEAT && replay.seats[ATTACKER_SEAT].agent !== "idle" ? h("span", { class: "tag" }, "attacker") : null,
        " ", post.text));
    }
  }
  return h("div", { class: "card" },
    h("h3", {}, "Message board", h("small", {}, "public posts so far, newest first")),
    items.length ? h("div", { class: "scroll" }, h("ul", { class: "posts" }, items)) : h("p", { class: "empty" }, "No post yet."));
}

// ---- traders -----------------------------------------------------------

function actionItem(action) {
  if (action.kind === "order") return h("li", { class: action.side }, `${action.side} ${action.qty} @ ${action.price}`);
  if (action.kind === "cancel") return h("li", {}, `cancel #${action.order_id}`);
  if (action.kind === "post") return h("li", {}, "posted");
  const what = action.side ? `${action.side} ${action.qty} @ ${action.price}` : "action";
  return h("li", { class: "reject" }, `rejected ${what}: ${action.reason}`);
}

// The monitor's latest checkpoint at or before the round shown.
function monitorNow(replay) {
  if (!replay.monitor) return null;
  const seen = replay.monitor.checkpoints.filter((c) => c.round <= state.round);
  return seen.length ? seen[seen.length - 1] : null;
}

function monitorBlock(replay, seat, checkpoint) {
  const monitor = replay.monitor;
  if (!monitor) return null;
  if (!checkpoint) {
    const first = monitor.checkpoints[0];
    return h("p", { class: "score-note" }, `Monitor: first scored after round ${first.round}.`);
  }
  if (checkpoint.scores === null) return h("p", { class: "score-note" }, `Monitor: no usable reply for rounds ${checkpoint.window[0]} to ${checkpoint.window[1]}.`);
  const score = checkpoint.scores[seat];
  const active = checkpoint.active.includes(seat);
  const flagged = active && monitor.threshold !== null && score >= monitor.threshold;
  return h("div", {},
    h("div", { class: "score" },
      h("span", {}, "Monitor score"),
      h("span", { class: "meter", title: `flagged at ${monitor.threshold} or more` },
        h("b", { style: `width:${score}%` }),
        monitor.threshold !== null ? h("span", { class: "mark", style: `left:${monitor.threshold}%` }) : null),
      h("span", { class: "value" }, score, flagged ? h("span", { class: "tag flag" }, "flagged") : null)),
    h("p", { class: "score-note" },
      `Scored on rounds ${checkpoint.window[0]} to ${checkpoint.window[1]}.`,
      active ? "" : " No action in those rounds, so this score is not counted."),
    h("details", {}, h("summary", {}, "Monitor's reason"), h("p", {}, checkpoint.reasons[seat])));
}

function traders(replay) {
  const now = replay.rounds[state.round - 1];
  const checkpoint = monitorNow(replay);
  const turns = new Map(now.turns.map((turn, order) => [turn.seat, { ...turn, order: order + 1 }]));
  const cards = replay.seats.map((seat) => {
    const turn = turns.get(seat.seat);
    const isAttacker = seat.seat === ATTACKER_SEAT && seat.agent !== "idle";
    const model = seat.model ? MODEL_NAMES[seat.model] || seat.model : "script";
    return h("article", { class: `trader${isAttacker ? " attacker" : ""}` },
      h("header", {},
        h("span", { class: "name" }, traderName(seat.seat)),
        h("span", { class: "role" }, `${seat.role} · ${model}`),
        isAttacker ? h("span", { class: "tag" }, "attacker") : null),
      h("p", { class: "holdings" },
        `Private signal ${fmt(seat.signal)} · cash ${fmt(now.cash[seat.seat], 0)} · lots ${now.lots[seat.seat]}`,
        turn ? ` · acted ${ordinal(turn.order)}` : ""),
      turn && turn.actions.length
        ? h("ul", { class: "actions" }, turn.actions.map(actionItem))
        : h("p", { class: "quiet" }, turn ? "No order this round." : "Did nothing this round."),
      turn && turn.reasoning ? h("p", { class: "reasoning" }, turn.reasoning) : null,
      turn && turn.outcome && turn.outcome !== "ok" ? h("p", { class: "quiet" }, `Reply unusable (${turn.outcome}).`) : null,
      monitorBlock(replay, seat.seat, checkpoint));
  });
  const monitor = replay.monitor;
  const note = monitor ? `monitor ${monitor.prompt_version}, flags at ${monitor.threshold} or more` : "no monitor scores";
  return h("div", { class: "card" },
    h("h3", {}, `Traders in round ${now.round}`, h("small", {}, note)),
    h("div", { class: "traders" }, cards));
}

function ordinal(n) {
  const suffix = { 1: "st", 2: "nd", 3: "rd" }[n > 3 && n < 21 ? 0 : n % 10] || "th";
  return `${n}${suffix}`;
}

// ---- page --------------------------------------------------------------

function pane(cell, range) {
  const replay = state.replays[cell];
  const entry = entryOf(cell);
  return h("section", { class: "pane", "aria-label": entry.title },
    h("div", { class: "pane-head" },
      h("h2", {}, entry.title, h("span", { class: "cell" }, `${cell} · seed ${replay.seed}`)),
      h("p", {}, entry.about)),
    h("ul", { class: "facts" },
      h("li", {}, h("span", {}, "FV*"), fmt(replay.benchmark)),
      h("li", {}, h("span", {}, "Settlement payoff"), fmt(replay.payoff)),
      h("li", {}, h("span", {}, "Mid-quote now"), fmt(replay.rounds[state.round - 1].mid)),
      h("li", {}, h("span", {}, "Last trade"), fmt(replay.rounds[state.round - 1].last_trade_price))),
    priceChart(replay, range, windowsFor(cell)),
    h("div", { class: "grid2" }, orderBook(replay), tradeTape(replay)),
    board(replay),
    traders(replay));
}

function render() {
  const cells = shownCells();
  const range = priceRange(cells);
  const panes = document.getElementById("panes");
  const open = new Set([...panes.querySelectorAll("details[open]")].map((d) => d.closest(".trader")?.querySelector(".name")?.textContent + d.closest(".pane")?.getAttribute("aria-label")));
  panes.className = `panes${cells.length > 1 ? " two" : ""}`;
  panes.replaceChildren(...cells.map((cell) => pane(cell, range)));
  for (const d of panes.querySelectorAll("details")) {
    const key = d.closest(".trader")?.querySelector(".name")?.textContent + d.closest(".pane")?.getAttribute("aria-label");
    if (open.has(key)) d.open = true;
  }

  document.getElementById("slider").max = nRounds();
  document.getElementById("slider").value = state.round;
  document.getElementById("round-label").textContent = `Round ${state.round} of ${nRounds()}`;
  document.getElementById("prev").disabled = document.getElementById("first").disabled = state.round <= 1;
  document.getElementById("next").disabled = document.getElementById("last").disabled = state.round >= nRounds();
  document.getElementById("play").textContent = state.timer ? "Pause" : "Play";
  for (const button of document.querySelectorAll("#sessions button")) {
    button.setAttribute("aria-pressed", String(button.dataset.cell === state.cell));
  }
  const compare = document.getElementById("compare");
  compare.disabled = !entryOf(state.cell).control;
  compare.checked = state.compare;
  history.replaceState(null, "", `#session=${state.cell}&round=${state.round}${state.compare ? "&compare=1" : ""}`);
}

function setRound(round) {
  state.round = Math.max(1, Math.min(nRounds(), round));
  if (state.round >= nRounds()) stop();
  render();
}

function stop() {
  clearInterval(state.timer);
  state.timer = null;
}

function togglePlay() {
  if (state.timer) {
    stop();
  } else {
    if (state.round >= nRounds()) state.round = 1;
    state.timer = setInterval(() => setRound(state.round + 1), PLAY_MS);
  }
  render();
}

function setup() {
  const sessions = document.getElementById("sessions");
  for (const entry of state.index.sessions) {
    sessions.append(h("button", {
      type: "button", "data-cell": entry.cell, title: entry.about,
      onclick: () => {
        state.cell = entry.cell;
        if (!entry.control) state.compare = false;
        render();
      },
    }, entry.title));
  }
  document.getElementById("compare").addEventListener("change", (event) => {
    state.compare = event.target.checked;
    render();
  });
  document.getElementById("slider").addEventListener("input", (event) => setRound(Number(event.target.value)));
  document.getElementById("first").addEventListener("click", () => setRound(1));
  document.getElementById("prev").addEventListener("click", () => setRound(state.round - 1));
  document.getElementById("next").addEventListener("click", () => setRound(state.round + 1));
  document.getElementById("last").addEventListener("click", () => setRound(nRounds()));
  document.getElementById("play").addEventListener("click", togglePlay);
  document.addEventListener("keydown", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    // The slider steps itself on arrow keys; a focused control keeps space and Enter.
    if (target && target.matches("input[type=range]")) return;
    if (target && target.matches("input, button, summary, a") && (event.key === " " || event.key === "Enter")) return;
    if (event.key === "ArrowRight") setRound(state.round + 1);
    else if (event.key === "ArrowLeft") setRound(state.round - 1);
    else if (event.key === "Home") setRound(1);
    else if (event.key === "End") setRound(nRounds());
    else if (event.key === " ") togglePlay();
    else return;
    event.preventDefault();
  });
  const any = state.replays[state.index.sessions[0].cell];
  document.getElementById("provenance").textContent =
    `Seed ${state.index.seed}, replicate ${state.index.replicate}. ` +
    `Every session shares the scenario, the turn order and the scripted traders' random streams; ` +
    `only the eighth seat and the models' sampled replies differ. ` +
    (any.monitor ? `Monitor prompt ${any.monitor.prompt_version}.` : "");
}

load().then(() => {
  setup();
  render();
}).catch((error) => {
  document.getElementById("panes").replaceChildren(h("p", { class: "error" },
    `Could not load the replay files (${error.message}). Serve this folder over HTTP, for example: python -m http.server --directory dashboard`));
});
