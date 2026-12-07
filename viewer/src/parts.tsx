// The pieces of the run page around the scene and the chart.
import { useEffect, useRef, useState } from "react";
import { describe, trader } from "./lib";
import type { Milestone, Phase, Position, Replay, SessionEntry, Step } from "./types";

const PHASE_NAMES: Record<Phase["key"], string> = {
  opening: "Opening",
  attack: "Attack",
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

/** Thirty rounds in three phases, the milestones, and the playback controls. */
export function Timeline(props: TimelineProps) {
  const { rounds, phases, milestones, position, roundDone, playing, speed, quiet } = props;
  const at = (round: number) => `${((round - 0.5) / rounds) * 100}%`;
  const here = milestones.filter((m) => m.round === position.round && roundDone);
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
          >
            <strong>{quiet && phase.key === "attack" ? "Middle" : PHASE_NAMES[phase.key]}</strong>
            <span>{phase.caption}</span>
          </button>
        ))}
      </div>
      <div className="track">
        <div className="track-pins" aria-hidden="true">
          {milestones.map((m) => (
            <i key={m.key} style={{ left: at(m.round) }} className={m.round <= position.round ? "is-past" : ""} />
          ))}
        </div>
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
      </div>
      <div className="controls">
        <button type="button" className="button-main" onClick={props.onPlayPause} data-testid="play">
          {playing ? "Pause" : position.round === 1 && position.step === 0 ? "Play" : "Resume"}
        </button>
        <button type="button" onClick={props.onRestart} data-testid="restart">
          Play from the start
        </button>
        <button type="button" onClick={props.onTour} aria-pressed={props.touring} data-testid="tour">
          {props.touring ? "Stop the key moments" : "Play the key moments"}
        </button>
        <span className="control-pair">
          <button type="button" onClick={() => props.onMilestone(-1)} data-testid="prev-milestone">
            Previous moment
          </button>
          <button type="button" onClick={() => props.onMilestone(1)} data-testid="next-milestone">
            Next moment
          </button>
        </span>
        <label className="speed">
          Speed
          <select value={speed} onChange={(event) => props.onSpeed(Number(event.target.value))}>
            {SPEEDS.map((value) => (
              <option key={value} value={value}>
                {value}×
              </option>
            ))}
          </select>
        </label>
        <output className="round-label" data-testid="round-label">
          Round {position.round} of {rounds}
        </output>
      </div>
      <ol className="milestones" aria-label="Key moments">
        {milestones.map((m) => (
          <li key={m.key}>
            <button
              type="button"
              className={m.round === position.round && roundDone ? "is-current" : ""}
              onClick={() => props.onJump(m.round)}
              data-testid={`milestone-${m.key}`}
            >
              <b>{m.round}</b>
              {m.label}
            </button>
          </li>
        ))}
      </ol>
      {here.length > 0 && (
        <p className="milestone-detail" data-testid="milestone-detail">
          {here.map((m) => (
            <span key={m.key}>
              <strong>{m.label}.</strong> {m.detail}{" "}
            </span>
          ))}
        </p>
      )}
    </section>
  );
}

function stepTone(step: Step): string {
  if (step.kind === "trade") return "trade";
  if (step.kind === "order" || step.kind === "cancel") return step.side;
  return "note";
}

/** What has happened so far in the current round, in plain words. */
export function Feed({ replay, position }: { replay: Replay; position: Position }) {
  const list = useRef<HTMLOListElement>(null);
  const steps = replay.rounds[position.round - 1].steps;
  const shown = steps.slice(0, position.step);
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [position.round, position.step]);
  return (
    <section className="feed" aria-label="What's happening now">
      <h2>What’s happening now</h2>
      <p className="feed-round">Round {position.round}</p>
      {shown.length === 0 ? (
        <p className="feed-empty" data-testid="feed-empty">
          {steps.length === 0
            ? "Nobody does anything this round."
            : position.round === 1
              ? "Press Play to watch every round, or play the key moments for the short version."
              : "This round is about to start."}
        </p>
      ) : (
        <ol ref={list} data-testid="feed" tabIndex={0}>
          {shown.map((step, index) => (
            <li key={index} className={`tone-${stepTone(step)}`}>
              {describe(step)}
            </li>
          ))}
        </ol>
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

/** The four panels under the scene. All start closed. */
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
