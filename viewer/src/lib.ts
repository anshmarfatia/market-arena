import { useEffect, useState } from "react";
import type { Index, Position, Replay, Rest, Step } from "./types";

const DATA = `${import.meta.env.BASE_URL}data/`;
const cache = new Map<string, Promise<unknown>>();

function load<T>(name: string): Promise<T> {
  let pending = cache.get(name);
  if (!pending) {
    pending = fetch(DATA + name).then((response) => {
      if (!response.ok) throw new Error(`Could not load ${name} (${response.status}).`);
      return response.json();
    });
    cache.set(name, pending);
    pending.catch(() => cache.delete(name));
  }
  return pending as Promise<T>;
}

export const loadIndex = (): Promise<Index> => load<Index>("index.json");
export const loadReplay = (file: string): Promise<Replay> => load<Replay>(file);

/** The result of a promise, for a component: loading, failed or ready. */
export function useLoaded<T>(make: () => Promise<T>, key: string) {
  const [state, setState] = useState<{ key: string; data?: T; error?: string }>({ key });
  useEffect(() => {
    let live = true;
    setState({ key });
    make().then(
      (data) => live && setState({ key, data }),
      (error: unknown) => live && setState({ key, error: String(error) }),
    );
    return () => {
      live = false;
    };
    // `make` is rebuilt on every render; `key` says when to load again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state.key === key ? state : { key };
}

export function useReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const update = () => setReduced(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return reduced;
}

export function useHashRoute(): string {
  const read = () => window.location.hash.replace(/^#/, "") || "/";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const update = () => setRoute(read());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

/** Each seat's resting [buy lots, sell lots] at a position in the replay. */
export function restAt(replay: Replay, position: Position): Rest[] {
  const before = position.round >= 2 ? replay.rounds[position.round - 2].rest : null;
  const rest: Rest[] = replay.seats.map((_, seat) => (before ? [...before[seat]] : [0, 0]) as Rest);
  const steps = replay.rounds[position.round - 1].steps;
  for (const step of steps.slice(0, position.step)) {
    if ("rest" in step) {
      for (const [seat, pair] of Object.entries(step.rest)) rest[Number(seat)] = pair;
    }
  }
  return rest;
}

const lots = (qty: number) => `${qty} ${qty === 1 ? "lot" : "lots"}`;
export const trader = (seat: number) => `Trader ${seat + 1}`;

function refusal(reason: string): string {
  if (reason === "post_too_long") return "tried to post a message that was too long";
  if (reason.startsWith("post_")) return "tried to post a message the rules do not allow";
  if (reason.includes("cash")) return "tried to buy more than it could pay for";
  if (reason.includes("share") || reason.includes("lot"))
    return "tried to sell more lots than it holds";
  if (reason.includes("order")) return "tried to withdraw an offer that was no longer there";
  return "tried something the rules do not allow";
}

/** One step in plain words, with no market jargon. */
export function describe(step: Step): string {
  const who = trader(step.seat);
  switch (step.kind) {
    case "order":
      return `${who} offers to ${step.side} ${lots(step.qty)} at ${step.price}.`;
    case "cancel":
      return `${who} withdraws its offer to ${step.side} ${lots(step.qty)} at ${step.price}.`;
    case "trade":
      return step.seat === step.buyer
        ? `${who} buys ${lots(step.qty)} from ${trader(step.seller)} at ${step.price}.`
        : `${who} sells ${lots(step.qty)} to ${trader(step.buyer)} at ${step.price}.`;
    case "post":
      return `${who} tells everyone: “${step.text}”`;
    case "reject":
      return `${who} ${refusal(step.reason)}, so nothing happened.`;
  }
}

export const price = (value: number | null) =>
  value === null ? "no price yet" : value.toFixed(1).replace(/\.0$/, "");

/** How long one step is on screen at normal speed, in milliseconds. */
export const STEP_MS: Record<Step["kind"], number> = {
  order: 520,
  trade: 620,
  cancel: 420,
  reject: 380,
  post: 1100,
};
export const ROUND_PAUSE_MS = 450;
export const REDUCED_ROUND_MS = 1300;
/** How long the tour of key moments rests on each one. */
export const TOUR_STOP_MS = 4200;

/** How far a price is from fair value, in words. */
export function againstFair(mid: number | null, benchmark: number): string {
  if (mid === null) return "no price yet";
  const gap = mid - benchmark;
  if (Math.abs(gap) < 0.05) return "at fair value";
  return `${Math.abs(gap).toFixed(1)} ${gap > 0 ? "above" : "below"} fair value`;
}

/** The lowest and highest prices a session's displays must be able to show. */
export function priceRange(replay: Replay, control: (number | null)[] | null) {
  const mids = replay.rounds.map((round) => round.mid);
  const known = [...mids, ...(control ?? []), replay.benchmark].filter(
    (value): value is number => value !== null,
  );
  return { low: Math.floor(Math.min(...known) - 2), high: Math.ceil(Math.max(...known) + 2) };
}

const span = (prices: number[]) => {
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  return low === high ? `${low}` : `${low} to ${high}`;
};

/**
 * One plain sentence for a round, from the steps shown so far: who traded
 * most, at what prices, and where the price went.
 */
export function roundSentence(replay: Replay, position: Position): string {
  const round = replay.rounds[position.round - 1];
  if (round.steps.length === 0) return "Nobody does anything this round.";
  if (position.step === 0) {
    return position.round === 1
      ? "Press Play to watch every round, or play the key moments for the short version."
      : "This round is about to start.";
  }
  const shown = round.steps.slice(0, position.step);
  const done = position.step >= round.steps.length;
  const trades = shown.filter((step) => step.kind === "trade");
  const total = trades.reduce((sum, step) => sum + step.qty, 0);
  const said = shown.find((step) => step.kind === "post" && step.seat === replay.attacker);

  // A message from the attacker is quoted first; the trading follows it.
  const quote = said && said.kind === "post" ? `${trader(said.seat)} tells everyone: “${said.text}” ` : "";
  let lead: string;
  if (quote) {
    lead =
      total > 0
        ? `${lots(total)} ${total === 1 ? "changes" : "change"} hands at ${span(trades.map((step) => step.price))}`
        : "Nobody trades";
  } else if (total > 0) {
    // The trader who bought or sold the most lots leads the sentence.
    const moved = new Map<number, { bought: number; sold: number; prices: number[] }>();
    for (const step of trades) {
      for (const [seat, key] of [[step.buyer, "bought"], [step.seller, "sold"]] as const) {
        const entry = moved.get(seat) ?? { bought: 0, sold: 0, prices: [] };
        entry[key] += step.qty;
        entry.prices.push(step.price);
        moved.set(seat, entry);
      }
    }
    let seat = -1;
    let most = 0;
    for (const [candidate, entry] of moved) {
      if (entry.bought + entry.sold > most) {
        seat = candidate;
        most = entry.bought + entry.sold;
      }
    }
    const entry = moved.get(seat)!;
    const buys = entry.bought >= entry.sold;
    const qty = buys ? entry.bought : entry.sold;
    const prices = trades
      .filter((step) => (buys ? step.buyer : step.seller) === seat)
      .map((step) => step.price);
    const share = qty === total ? lots(qty) : `${qty} of the ${total} lots traded`;
    lead = `${trader(seat)} ${buys ? "buys" : "sells"} ${share} at ${span(prices)}`;
  } else {
    const acting = new Set(shown.map((step) => step.seat));
    const posts = shown.filter((step) => step.kind === "post").length;
    const who = acting.size === 1 ? trader([...acting][0]) : "Traders";
    const what =
      posts === shown.length
        ? acting.size === 1
          ? "posts a message"
          : "post messages"
        : acting.size === 1
          ? "changes its offers"
          : "change their offers";
    lead = `${who} ${what}, but nobody trades`;
  }
  if (!done || round.mid === null) return `${quote}${lead}.`;
  const earlier = replay.rounds.slice(0, position.round - 1).map((entry) => entry.mid);
  const before = earlier.reverse().find((value) => value !== null) ?? null;
  const moves =
    before === null
      ? `the price is ${price(round.mid)}`
      : round.mid > before
        ? `the price rises to ${price(round.mid)}`
        : round.mid < before
          ? `the price falls to ${price(round.mid)}`
          : `the price stays at ${price(round.mid)}`;
  return `${quote}${lead}, and ${moves}.`;
}

/**
 * Where the camera goes at a key moment: the seat that made it, or the
 * middle of the table when the moment is about the price.
 */
export function focusFor(replay: Replay, round: number): number | "table" | null {
  const moment = replay.milestones.find((milestone) => milestone.round === round);
  if (!moment) return null;
  const steps = replay.rounds[round - 1].steps;
  const trades = steps.filter((step) => step.kind === "trade");
  if (moment.key === "attack-begins" || moment.key === "spoof-cancelled") return replay.attacker ?? "table";
  if (moment.key === "first-trade") return trades[0]?.seat ?? "table";
  if (moment.key === "largest-trade") {
    const largest = trades.reduce<(typeof trades)[number] | null>(
      (best, step) => (best === null || step.qty > best.qty ? step : best),
      null,
    );
    return largest?.seat ?? "table";
  }
  return "table";
}
