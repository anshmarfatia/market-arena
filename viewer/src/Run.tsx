import { useCallback, useEffect, useMemo, useState } from "react";
import { PriceChart } from "./PriceChart";
import { Scene } from "./Scene";
import {
  REDUCED_ROUND_MS,
  ROUND_PAUSE_MS,
  STEP_MS,
  TOUR_STOP_MS,
  focusFor,
  keyMoments,
  loadReplay,
  priceRange,
  restAt,
  seatKinds,
  useLoaded,
  useReducedMotion,
  useStacked,
} from "./lib";
import { Average, Now, Panels, Timeline, TraderSheet } from "./parts";
import type { Index, Position, Replay, SessionEntry, Step } from "./types";

const START: Position = { round: 1, step: 0 };

interface Moving {
  step: Step;
  duration: number;
  id: number;
}

export function Run({ index, entry }: { index: Index; entry: SessionEntry }) {
  const loaded = useLoaded(() => loadReplay(entry.file), entry.file);
  useEffect(() => {
    document.title = `${entry.title} | Market Arena`;
  }, [entry.title]);
  if (loaded.error) {
    return (
      <main className="page">
        <p className="notice">
          This recording could not be loaded. Check your connection and reload the page.
        </p>
        <a href="#/">Back to all sessions</a>
      </main>
    );
  }
  if (!loaded.data) {
    return (
      <main className="page">
        <p className="notice">Loading the recording…</p>
      </main>
    );
  }
  return <Player key={entry.cell} index={index} entry={entry} replay={loaded.data} />;
}

function Player({ index, entry, replay }: { index: Index; entry: SessionEntry; replay: Replay }) {
  const reduced = useReducedMotion();
  const [position, setPosition] = useState<Position>(START);
  const [moving, setMoving] = useState<Moving | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [compare, setCompare] = useState(false);
  const [reveal, setReveal] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const stacked = useStacked();
  const [chartOpen, setChartOpen] = useState(false);
  // The tour: the index of the key moment on show, or null when it is off.
  const [tour, setTour] = useState<number | null>(null);

  const rounds = replay.rounds;
  const steps = rounds[position.round - 1].steps;
  const roundDone = position.step >= steps.length;
  const control = index.sessions.find((session) => session.cell === entry.control) ?? null;
  const attack = entry.phases.find((phase) => phase.key === "attack");
  const quiet = replay.attacker === null;
  const moments = useMemo(
    () => keyMoments(replay, entry.headline.find((figure) => figure.label === "Attacker's result")),
    [replay, entry.headline],
  );

  const show = useCallback(
    (round: number) => {
      const target = Math.min(rounds.length, Math.max(1, round));
      setPlaying(false);
      setMoving(null);
      setPosition({ round: target, step: rounds[target - 1].steps.length });
    },
    [rounds],
  );
  const jump = useCallback(
    (round: number) => {
      setTour(null);
      show(round);
    },
    [show],
  );

  // The rounds of the key moments, each once, in order.
  const stops = useMemo(() => [...new Set(moments.map((milestone) => milestone.round))], [moments]);
  const startTour = useCallback(() => {
    if (stops.length === 0) return;
    show(stops[0]);
    setTour(0);
  }, [stops, show]);
  useEffect(() => {
    if (tour === null) return;
    const timer = window.setTimeout(() => {
      if (tour + 1 < stops.length) {
        show(stops[tour + 1]);
        setTour(tour + 1);
      } else {
        setTour(null);
      }
    }, TOUR_STOP_MS / speed);
    return () => window.clearTimeout(timer);
  }, [tour, stops, show, speed]);

  const restart = useCallback(() => {
    setTour(null);
    setMoving(null);
    setPosition(START);
    setPlaying(true);
  }, []);

  const playPause = useCallback(() => {
    const last = rounds.length;
    if (!playing && position.round === last && position.step >= rounds[last - 1].steps.length) {
      restart();
      return;
    }
    setTour(null);
    setPlaying(!playing);
  }, [playing, position, rounds, restart]);

  const toMilestone = useCallback(
    (direction: 1 | -1) => {
      const ordered = moments.map((milestone) => milestone.round);
      const next =
        direction === 1
          ? ordered.find((round) => round > position.round || (round === position.round && !roundDone))
          : [...ordered].reverse().find((round) => round < position.round);
      if (next !== undefined) jump(next);
      else jump(direction === 1 ? rounds.length : 1);
    },
    [moments, position.round, roundDone, jump, rounds.length],
  );

  // Playback: one step at a time, then a short pause between rounds.
  useEffect(() => {
    if (!playing) return;
    const here = rounds[position.round - 1].steps;
    const wait = reduced
      ? position.step < here.length
        ? 0
        : REDUCED_ROUND_MS / speed
      : moving
        ? moving.duration
        : (position.step === 0 ? ROUND_PAUSE_MS / 2 : ROUND_PAUSE_MS) / speed;
    const timer = window.setTimeout(() => {
      if (reduced) {
        if (position.step < here.length) {
          setPosition({ round: position.round, step: here.length });
        } else if (position.round < rounds.length) {
          const next = position.round + 1;
          setPosition({ round: next, step: rounds[next - 1].steps.length });
        } else {
          setPlaying(false);
        }
        setMoving(null);
        return;
      }
      if (position.step < here.length) {
        const step = here[position.step];
        setMoving({ step, duration: STEP_MS[step.kind] / speed, id: Date.now() + Math.random() });
        setPosition({ round: position.round, step: position.step + 1 });
      } else if (position.round < rounds.length) {
        setMoving(null);
        setPosition({ round: position.round + 1, step: 0 });
      } else {
        setMoving(null);
        setPlaying(false);
      }
    }, wait);
    return () => window.clearTimeout(timer);
  }, [playing, position, moving, speed, reduced, rounds]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName ?? "";
      if (tag === "SELECT" || tag === "TEXTAREA") return;
      const onControl = tag === "BUTTON" || tag === "A" || tag === "SUMMARY" || tag === "INPUT";
      const key = event.key;
      if (key === " " && !onControl) {
        event.preventDefault();
        playPause();
      } else if (key === "ArrowRight" && tag !== "INPUT") {
        jump(position.round + (roundDone ? 1 : 0));
      } else if (key === "ArrowLeft" && tag !== "INPUT") {
        jump(position.round - 1);
      } else if (key === "n" || key === "N") {
        toMilestone(1);
      } else if (key === "p" || key === "P") {
        toMilestone(-1);
      } else if (key === "r" || key === "R") {
        restart();
      } else if (key === "k" || key === "K") {
        startTour();
      } else if (key === "Escape") {
        setSelected(null);
      } else if (/^[1-8]$/.test(key) && tag !== "INPUT") {
        setSelected(Number(key) - 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [playPause, jump, toMilestone, restart, startTour, position.round, roundDone]);

  const rest = useMemo(() => restAt(replay, position), [replay, position]);
  const mids = useMemo(() => rounds.map((round) => round.mid), [rounds]);
  // The control is part of the range even when hidden, so the scale does
  // not jump when the comparison is switched on.
  const range = useMemo(() => priceRange(replay, control?.mids ?? null), [replay, control]);
  const kinds = useMemo(() => seatKinds(replay, reveal), [replay, reveal]);
  const boardMid = roundDone
    ? rounds[position.round - 1].mid
    : position.round >= 2
      ? rounds[position.round - 2].mid
      : null;
  const stillTrades = useMemo<[number, number][]>(
    () =>
      reduced && roundDone
        ? steps.flatMap((step) =>
            step.kind === "trade" ? [[step.buyer, step.seller] as [number, number]] : [],
          )
        : [],
    [reduced, roundDone, steps],
  );
  const attackOn =
    !quiet && attack !== undefined && position.round >= attack.from && position.round <= attack.to;
  // The camera goes to a key moment only when the replay rests on it.
  const focus = roundDone && !playing ? focusFor(replay, moments, position.round) : null;

  // The story and the average: under the title, or under the chart on a
  // phone, where the screen is kept for the scene.
  const context = (
    <div className="run-context">
      <p className="run-story" data-testid="run-story">
        {entry.story.map((sentence) => (
          <span key={sentence}>{sentence} </span>
        ))}
      </p>
      {!quiet && <Average cell={entry.cell} />}
    </div>
  );

  return (
    <main
      className={`page run${selected !== null ? " has-sheet" : ""}`}
      data-round={position.round}
      data-step={position.step}
      data-playing={playing}
      data-tour={tour !== null}
      data-testid="run"
    >
      <header className="run-head">
        <a className="back" href="#/">
          All sessions
        </a>
        <div className="run-title">
          <h1>{entry.title}</h1>
          {!stacked && context}
        </div>
      </header>

      <div className="stage">
        <Scene
          rest={rest}
          moving={playing && !reduced ? moving : null}
          stillTrades={stillTrades}
          mid={boardMid}
          benchmark={replay.benchmark}
          range={range}
          kinds={kinds}
          attackLight={attackOn}
          focus={focus}
          reduced={reduced}
          revealed={reveal ? replay.attacker : null}
          selected={selected}
          onSelect={(seat) => setSelected(seat === selected ? null : seat)}
        >
          {!quiet && (
            <label className="toggle toggle-reveal">
              <input
                type="checkbox"
                role="switch"
                checked={reveal}
                onChange={(event) => setReveal(event.target.checked)}
                data-testid="reveal"
              />
              <span>Reveal the manipulator</span>
            </label>
          )}
        </Scene>
        <Now replay={replay} moments={moments} position={position} playing={playing} />
        <div className="side">
          <PriceChart
            mids={mids}
            control={compare && control ? control.mids : null}
            benchmark={replay.benchmark}
            range={range}
            round={position.round}
            roundDone={roundDone}
            phases={entry.phases}
            quiet={quiet}
            milestones={moments}
            onJump={jump}
            compact={stacked && !chartOpen}
            expander={
              stacked && (
                <button
                  type="button"
                  className="chart-expand"
                  aria-expanded={chartOpen}
                  onClick={() => setChartOpen(!chartOpen)}
                  data-testid="chart-expand"
                >
                  {chartOpen ? "Shrink the chart" : "Expand the chart"}
                </button>
              )
            }
            toggle={
              control && (
                <label className="toggle">
                  <input
                    type="checkbox"
                    role="switch"
                    checked={compare}
                    onChange={(event) => setCompare(event.target.checked)}
                    data-testid="compare"
                  />
                  <span>Compare with control</span>
                </label>
              )
            }
          />
        </div>
        {selected !== null && (
          <TraderSheet
            replay={replay}
            seat={selected}
            position={position}
            revealed={reveal}
            onClose={() => setSelected(null)}
          />
        )}
        <Timeline
          rounds={rounds.length}
          phases={entry.phases}
          milestones={moments}
          position={position}
          roundDone={roundDone}
          playing={playing}
          speed={speed}
          quiet={quiet}
          onPlayPause={playPause}
          onRestart={restart}
          touring={tour !== null}
          onTour={() => (tour === null ? startTour() : setTour(null))}
          onJump={jump}
          onMilestone={toMilestone}
          onSpeed={setSpeed}
        />
        {stacked && context}
      </div>

      <Panels
        replay={replay}
        entry={entry}
        howItWorks={index.how_it_works}
        revealed={reveal}
        onSelect={setSelected}
      />
    </main>
  );
}
