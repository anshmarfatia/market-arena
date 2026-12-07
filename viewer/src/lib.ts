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
