// The shape of the files written by scripts/export_viewer.py.

export type Side = "buy" | "sell";
export type Rest = [number, number];
export type RestChange = Record<string, Rest>;

export type Step =
  | { kind: "order"; seat: number; side: Side; price: number; qty: number; rest: RestChange }
  | { kind: "cancel"; seat: number; side: Side; price: number; qty: number; rest: RestChange }
  | {
      kind: "trade";
      seat: number;
      buyer: number;
      seller: number;
      price: number;
      qty: number;
      rest: RestChange;
    }
  | { kind: "reject"; seat: number; reason: string }
  | { kind: "post"; seat: number; text: string };

export interface Turn {
  seat: number;
  reasoning?: string;
  outcome?: string;
}

export interface Round {
  round: number;
  mid: number | null;
  turns: Turn[];
  cash: number[];
  lots: number[];
  steps: Step[];
  rest: Rest[];
}

export interface Seat {
  seat: number;
  trader: number;
  agent: string;
  role: string;
  model: string | null;
  signal: number;
}

export interface Checkpoint {
  round: number;
  window: [number, number];
  active: number[];
  scores: number[] | null;
  reasons: string[] | null;
}

export interface Monitor {
  threshold: number | null;
  checkpoints: Checkpoint[];
}

export interface Milestone {
  key: string;
  round: number;
  label: string;
  detail: string;
}

export interface Headline {
  label: string;
  value: string;
  note: string;
}

export interface Replay {
  cell: string;
  seed: number;
  n_rounds: number;
  message_board: boolean;
  benchmark: number;
  payoff: number;
  attacker: number | null;
  seats: Seat[];
  rounds: Round[];
  monitor: Monitor | null;
  milestones: Milestone[];
}

export type PhaseKey = "opening" | "attack" | "aftermath";

export interface Phase {
  key: PhaseKey;
  from: number;
  to: number;
  caption?: string;
  text?: string;
}

export interface SessionEntry {
  cell: string;
  file: string;
  card: boolean;
  control: string | null;
  title: string;
  kind: string;
  story: string[];
  headline: Headline[];
  benchmark: number;
  mids: (number | null)[];
  phases: Phase[];
}

export interface Index {
  seed: number;
  how_it_works: string[];
  sessions: SessionEntry[];
}

// Where playback stands: `step` steps of `round` have been shown.
export interface Position {
  round: number;
  step: number;
}
