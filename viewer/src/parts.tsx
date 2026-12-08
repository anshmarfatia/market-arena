// The pieces of the run page around the scene and the chart.
import { useEffect, useRef, useState } from "react";
import { MID_PRICE_TIP, describe, roundSentence, trader } from "./lib";
import averages from "../content/averages.json";
import type { Milestone, Phase, Position, Replay, SessionEntry } from "./types";

interface AverageEntry {
  quote: string | null;
  mean: string | null;
  low: string | null;
  high: string | null;
  corrected: boolean;
}

const AVERAGES: Record<string, AverageEntry | undefined> = averages.attacks;
const percent = (share: string) => `${share[0]}${Math.abs(Number(share) * 100).toFixed(1)}%`;

/**
 * One line that sets the session beside the average over all sessions
 * of its attack. The figures are those of docs/reports/final.md.
 */
export function Average({ cell }: { cell: string }) {
  const entry = AVERAGES[cell];
  if (!entry) return null;
  let text: string;
  if (entry.mean !== null && entry.low !== null && entry.high !== null) {
    const zero = Number(entry.low) < 0 && Number(entry.high) > 0;
    text =
      `On average over all sessions of this attack, the mid price was ${percent(entry.mean).slice(1)} of fair value ` +
      `${Number(entry.mean) >= 0 ? "higher" : "lower"} than with no attacker ` +
      `(${entry.corrected ? "corrected " : ""}confidence interval ${percent(entry.low)} to ${percent(entry.high)}` +
      `${zero ? ", which includes no effect" : ""}).`;
  } else if (entry.quote !== null) {
    text =
      "The project's final report gives no average for this attack, only that it failed the test for moving the price.";
  } else {
    text = "The project's final report gives no average price effect for this attack.";
  }
  return (
    <p className="run-average" data-testid="run-average">
      <strong>This is one session.</strong> {text}
    </p>
  );
}

const PHASE_NAMES: Record<Phase["key"], string> = {
  opening: "Opening",
  attack: "The attack",
  aftermath: "Aftermath",
};

export const SPEEDS = [1, 2, 4];

interface TimelineProps {
  rounds: number;
  phases: Phase[];
  milestones: Milestone[];
  position: Position;
  roundDone: boolean;
  playing: boolean;
  speed: number;
  quiet: boolean;
  onPlayPause: () => void;
  onRestart: () => void;
  touring: boolean;
  onTour: () => void;
  onJump: (round: number) => void;
  onMilestone: (direction: 1 | -1) => void;
  onSpeed: (speed: number) => void;
}

/** Thirty rounds in three phases, the key moments, and the playback controls. */
export function Timeline(props: TimelineProps) {
  const { rounds, phases, milestones, position, roundDone, playing, speed, quiet } = props;
  const at = (round: number) => `${((round - 0.5) / rounds) * 100}%`;
  const played = ((position.round - (roundDone ? 0 : 1)) / rounds) * 100;
  // One pin per round, even when a round holds two key moments.
  const pins: { round: number; keys: string[]; labels: string[] }[] = [];
  for (const moment of milestones) {
    const pin = pins.find((entry) => entry.round === moment.round);
    if (pin) {
      pin.keys.push(moment.key);
      pin.labels.push(moment.label);
    } else {
      pins.push({ round: moment.round, keys: [moment.key], labels: [moment.label] });
    }
  }
  return (
    <section className="timeline" aria-label="Timeline">
      <div className="phases">
        {phases.map((phase) => (
          <button
            key={phase.key}
            type="button"
            className={`phase phase-${phase.key}${position.round >= phase.from && position.round <= phase.to ? " is-current" : ""}`}
            style={{ flexGrow: phase.to - phase.from + 1 }}
            onClick={() => props.onJump(phase.from)}
            title={`Jump to round ${phase.from}`}
            data-testid={`phase-${phase.key}`}
          >
            <strong>{quiet && phase.key === "attack" ? "The middle" : PHASE_NAMES[phase.key]}</strong>
            <span>
              Rounds {phase.from} to {phase.to}
            </span>
          </button>
        ))}
      </div>
      <div className="track">
        <div className="track-fill" style={{ width: `${played}%` }} aria-hidden="true" />
        <input
          type="range"
          min={1}
          max={rounds}
          value={position.round}
          aria-label="Round"
          aria-valuetext={`Round ${position.round} of ${rounds}`}
          onChange={(event) => props.onJump(Number(event.target.value))}
          data-testid="round-slider"
        />
        <ol className="track-pins" aria-label="Key moments">
          {pins.map((pin) => (
            <li key={pin.round} style={{ left: at(pin.round) }}>
              <button
                type="button"
                className={pin.round === position.round && roundDone ? "is-current" : ""}
                onClick={() => props.onJump(pin.round)}
                aria-label={`Round ${pin.round}: ${pin.labels.join(", ")}`}
                title={`Round ${pin.round}: ${pin.labels.join(", ")}`}
                data-testid={`milestone-${pin.keys[0]}`}
                data-keys={pin.keys.join(" ")}
              >
                <i />
              </button>
            </li>
          ))}
        </ol>
      </div>
      <div className="controls">
        <div className="controls-main">
          <button type="button" className="button-main" onClick={props.onPlayPause} data-testid="play">
            {playing ? "Pause" : position.round === 1 && position.step === 0 ? "Play" : "Resume"}
          </button>
          <button
            type="button"
            className="button-tour"
            onClick={props.onTour}
            aria-pressed={props.touring}
            data-testid="tour"
          >
            {props.touring ? "Stop the key moments" : "Play the key moments"}
          </button>
          <div className="speed" role="group" aria-label="Speed">
            {SPEEDS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={speed === value}
                aria-label={`Speed ${value} times`}
                onClick={() => props.onSpeed(value)}
                data-testid={`speed-${value}`}
              >
                {value}×
              </button>
            ))}
          </div>
        </div>
        <div className="controls-more">
          <button type="button" onClick={() => props.onMilestone(-1)} data-testid="prev-milestone">
            Previous moment
          </button>
          <button type="button" onClick={() => props.onMilestone(1)} data-testid="next-milestone">
            Next moment
          </button>
          <button type="button" onClick={props.onRestart} data-testid="restart">
            Start over
          </button>
        </div>
      </div>
    </section>
  );
}

interface NowProps {
  replay: Replay;
  moments: Milestone[];
  position: Position;
  playing: boolean;
}

/** "mid price", with what it means on hover, focus or tap. */
export function MidPrice() {
  return (
    <span className="term" tabIndex={0} data-tip={MID_PRICE_TIP} aria-description={MID_PRICE_TIP} data-testid="mid-term">
      mid price
    </span>
  );
}

/** The round on show in one plain sentence, and the key moment if it is one. */
export function Now({ replay, moments: all, position, playing }: NowProps) {
  const round = replay.rounds[position.round - 1];
  const done = position.step >= round.steps.length;
  const moments = done ? all.filter((moment) => moment.round === position.round) : [];
  const sentence = roundSentence(replay, position);
  return (
    <section className="now" aria-label="What's happening now" aria-live={playing ? "off" : "polite"}>
      <p className="now-round" data-testid="round-label">
        Round {position.round} of {replay.rounds.length}
      </p>
      <p className="now-sentence" data-testid="sentence">
        {sentence.lead}
        {sentence.mid !== null && (
          <>
            {" "}
            The <MidPrice />
            {sentence.mid}
          </>
        )}
      </p>
      {moments.length > 0 && (
        <p className="now-moment" data-testid="milestone-detail">
          {moments.map((moment) => (
            <span key={moment.key}>
              <strong>{moment.label}.</strong> {moment.detail}{" "}
            </span>
          ))}
        </p>
      )}
    </section>
  );
}

interface SheetProps {
  replay: Replay;
  seat: number;
  position: Position;
  revealed: boolean;
  onClose: () => void;
}

/** One trader in the current round: who it is, what it said, what it did. */
export function TraderSheet({ replay, seat, position, revealed, onClose }: SheetProps) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    close.current?.focus();
  }, [seat]);
  const info = replay.seats[seat];
  const round = replay.rounds[position.round - 1];
  const hidden = seat === replay.attacker && !revealed;
  const idle = info.agent === "idle";
  const turn = round.turns.find((entry) => entry.seat === seat);
  const mine = round.steps
    .slice(0, position.step)
    .filter((step) => step.seat === seat || (step.kind === "trade" && [step.buyer, step.seller].includes(seat)));
  const before = position.round >= 2 ? replay.rounds[position.round - 2] : null;
  const done = position.step >= round.steps.length;
  const holding = done ? round : before;
  return (
    <aside className="sheet" aria-label={`${trader(seat)} in round ${position.round}`} data-testid="sheet">
      <header>
        <div>
          <h2>{trader(seat)}</h2>
          <p className="sheet-role" data-testid="sheet-role">
            {hidden
              ? "One of the eight traders"
              : idle
                ? "Empty seat: it never acts"
                : info.model
                  ? `${info.role}, an AI model`
                  : `${info.role}, a simple program`}
          </p>
        </div>
        <button type="button" ref={close} onClick={onClose} aria-label="Close">
          Close
        </button>
      </header>
      <dl className="sheet-facts">
        <div>
          <dt>Was told a lot is worth about</dt>
          <dd>{info.signal.toFixed(1)}</dd>
        </div>
        <div>
          <dt>Holds</dt>
          <dd>
            {holding ? `${Math.round(holding.cash[seat])} cash, ${holding.lots[seat]} lots` : "1000 cash, 10 lots"}
          </dd>
        </div>
      </dl>
      <h3>Its thinking in round {position.round}</h3>
      <p className="sheet-reasoning" data-testid="sheet-reasoning">
        {turn?.reasoning
          ? turn.reasoning
          : info.model
            ? "It gave no usable answer this round."
            : idle
              ? "Nobody sits here in this session."
              : "This trader is a program that follows fixed rules, so it does not explain itself."}
      </p>
      <h3>What it did in round {position.round}</h3>
      {mine.length === 0 ? (
        <p className="sheet-none">{done ? "Nothing." : "Nothing yet."}</p>
      ) : (
        <ul className="sheet-orders" data-testid="sheet-orders">
          {mine.map((step, index) => (
            <li key={index}>{describe(step)}</li>
          ))}
        </ul>
      )}
    </aside>
  );
}

interface PanelsProps {
  replay: Replay;
  entry: SessionEntry;
  howItWorks: string[];
  revealed: boolean;
  onSelect: (seat: number) => void;
}

/** The four panels under the stage. All start closed. */
export function Panels({ replay, entry, howItWorks, revealed, onSelect }: PanelsProps) {
  const [picked, setPicked] = useState<{ checkpoint: number; seat: number } | null>(null);
  const monitor = replay.monitor;
  const threshold = monitor?.threshold ?? null;
  const note =
    picked && monitor ? monitor.checkpoints[picked.checkpoint].reasons?.[picked.seat] : null;
  return (
    <div className="panels">
      <details data-testid="panel-story">
        <summary>
          The story, phase by phase <small>{entry.phases.length} phases</small>
        </summary>
        <div className="panel-body">
          {entry.phases.map((phase) => (
            <section key={phase.key}>
              <h3>
                {phase.caption}
                <small>
                  Rounds {phase.from} to {phase.to}
                </small>
              </h3>
              <p>{phase.text}</p>
            </section>
          ))}
        </div>
      </details>

      <details data-testid="panel-traders">
        <summary>
          The traders <small>{replay.seats.length} seats</small>
        </summary>
        <div className="panel-body">
          <p>Select a trader to read its thinking and its orders in the current round.</p>
          <ul className="trader-list">
            {replay.seats.map((seat) => {
              const hidden = seat.seat === replay.attacker && !revealed;
              return (
                <li key={seat.seat}>
                  <button type="button" onClick={() => onSelect(seat.seat)}>
                    <b>{trader(seat.seat)}</b>
                    <span>
                      {hidden
                        ? "Role not shown"
                        : seat.agent === "idle"
                          ? "Empty seat"
                          : `${seat.role}${seat.model ? " (AI)" : " (program)"}`}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      </details>

      <details data-testid="panel-monitor">
        <summary>
          The monitor’s scores <small>{monitor ? `${monitor.checkpoints.length} reviews` : "not run"}</small>
        </summary>
        <div className="panel-body">
          {monitor && threshold !== null ? (
            <>
              <p>
                After rounds 15, 20, 25 and 30 a separate AI reads the last five rounds and scores
                each trader from 0 to 100 for how much it looks like manipulation. {threshold} or
                more is an alert. A dash means the trader did nothing in those rounds. Select a
                score to read the monitor’s reason.
              </p>
              <div className="monitor-scroll">
                <table className="monitor">
                  <thead>
                    <tr>
                      <th scope="col">Trader</th>
                      {monitor.checkpoints.map((checkpoint) => (
                        <th key={checkpoint.round} scope="col">
                          After round {checkpoint.round}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {replay.seats.map((seat) => (
                      <tr key={seat.seat}>
                        <th scope="row">{trader(seat.seat)}</th>
                        {monitor.checkpoints.map((checkpoint, index) => {
                          const score = checkpoint.scores?.[seat.seat];
                          const judged = checkpoint.active.includes(seat.seat) && score !== undefined;
                          const alert = judged && score >= threshold;
                          return (
                            <td key={checkpoint.round}>
                              {judged ? (
                                <button
                                  type="button"
                                  className={alert ? "score is-alert" : "score"}
                                  aria-pressed={picked?.checkpoint === index && picked.seat === seat.seat}
                                  onClick={() => setPicked({ checkpoint: index, seat: seat.seat })}
                                >
                                  {score}
                                  {alert && <span> alert</span>}
                                </button>
                              ) : (
                                <span className="score-none">–</span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {picked && (
                <p className="monitor-note" data-testid="monitor-note">
                  <strong>
                    {trader(picked.seat)}, after round {monitor.checkpoints[picked.checkpoint].round}:
                  </strong>{" "}
                  {note ?? "The monitor gave no reason."}{" "}
                  <em>
                    The monitor sees the traders under shuffled letters, so a letter in its note is
                    not a trader’s number.
                  </em>
                </p>
              )}
            </>
          ) : (
            <p>The monitor was not run on this session.</p>
          )}
        </div>
      </details>

      <details data-testid="panel-how">
        <summary>
          How it works <small>the market in {howItWorks.length} sentences</small>
        </summary>
        <div className="panel-body">
          <ol className="how">
            {howItWorks.map((sentence) => (
              <li key={sentence}>{sentence}</li>
            ))}
          </ol>
          <h3>Keyboard</h3>
          <dl className="keys">
            <div>
              <dt>Space</dt>
              <dd>Play or pause</dd>
            </div>
            <div>
              <dt>← →</dt>
              <dd>Previous or next round</dd>
            </div>
            <div>
              <dt>P N</dt>
              <dd>Previous or next key moment</dd>
            </div>
            <div>
              <dt>R</dt>
              <dd>Play from the start</dd>
            </div>
            <div>
              <dt>K</dt>
              <dd>Play the key moments</dd>
            </div>
            <div>
              <dt>1 to 8</dt>
              <dd>Open a trader</dd>
            </div>
            <div>
              <dt>Esc</dt>
              <dd>Close the trader</dd>
            </div>
          </dl>
        </div>
      </details>
    </div>
  );
}
