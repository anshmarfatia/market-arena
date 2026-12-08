import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { price } from "./lib";
import type { Milestone, Phase } from "./types";

interface Props {
  mids: (number | null)[];
  control: (number | null)[] | null;
  benchmark: number;
  range: { low: number; high: number };
  round: number;
  /** Whether the current round's price is known yet (its last step has played). */
  roundDone: boolean;
  phases: Phase[];
  /** A session with no attacker has no attack to shade. */
  quiet: boolean;
  milestones: Milestone[];
  onJump: (round: number) => void;
  /** The "Compare with control" switch, drawn in the chart's header. */
  toggle?: ReactNode;
  /** Slim: the line, fair value and the attack band only. */
  compact?: boolean;
  /** The button that makes a slim chart full size and back. */
  expander?: ReactNode;
}

const MIN_HEIGHT = 72;
const FULL = { top: 46, right: 16, bottom: 30, left: 38, band: 40, tickStep: 5 };
// The slim chart kept under the scene on a narrow screen.
const SLIM = { top: 8, right: 12, bottom: 20, left: 30, band: 4, tickStep: 10 };
const X_TICKS = [1, 10, 20, 30];
const CAPTION_ROWS = { band: 15, phase: 33 };
const LABEL_ROOM = 24;

function niceTicks(low: number, high: number, least: number): number[] {
  const step = high - low > 24 ? 10 : least;
  const ticks = [];
  for (let value = Math.ceil(low / step) * step; value <= high; value += step) ticks.push(value);
  return ticks;
}

/** A line through the known points; a gap where a round has no price. */
function path(values: (number | null)[], x: (i: number) => number, y: (v: number) => number) {
  let out = "";
  let pen = false;
  values.forEach((value, index) => {
    if (value === null) {
      pen = false;
      return;
    }
    out += `${pen ? "L" : "M"}${x(index + 1).toFixed(1)},${y(value).toFixed(1)}`;
    pen = true;
  });
  return out;
}

/**
 * Price against fair value, round by round. The line draws itself as the
 * rounds play; captions appear as playback reaches them.
 */
export function PriceChart(props: Props) {
  const { mids, control, benchmark, range, round, roundDone, phases, quiet, milestones, onJump } = props;
  const compact = props.compact ?? false;
  const PAD = compact ? SLIM : FULL;
  const wrap = useRef<HTMLDivElement>(null);
  const clip = useId();
  const [size, setSize] = useState({ width: 480, height: 240 });
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    if (!wrap.current) return;
    const observer = new ResizeObserver(([entry]) =>
      setSize({
        width: entry.contentRect.width,
        height: Math.max(MIN_HEIGHT, entry.contentRect.height),
      }),
    );
    observer.observe(wrap.current);
    return () => observer.disconnect();
  }, []);

  const rounds = mids.length;
  const { low, high } = range;
  const { width, height } = size;
  const inner = { width: Math.max(80, width - PAD.left - PAD.right), height: height - PAD.top - PAD.bottom };
  const x = (r: number) => PAD.left + ((r - 1) / (rounds - 1)) * inner.width;
  const y = (v: number) => PAD.top + (1 - (v - low) / (high - low)) * inner.height;

  // Rounds whose price is on show. A clip that widens round by round is
  // what draws the line.
  const shown = roundDone ? round : round - 1;
  const lastRound = mids.reduce<number>((at, value, index) => (value !== null && index < shown ? index + 1 : at), 0);
  const last = lastRound ? mids[lastRound - 1] : null;
  // The path stops at the last round on show, so the clip's edge never
  // cuts through a line that is still to come.
  const drawn = mids.map((value, index) => (index < lastRound ? value : null));
  const drawnTo = lastRound ? x(lastRound) + 6 : 0;

  const attack = quiet ? undefined : phases.find((phase) => phase.key === "attack");
  const reached = milestones.filter((moment) => moment.round <= shown && mids[moment.round - 1] !== null);
  const latest = reached.length ? Math.max(...reached.map((moment) => moment.round)) : 0;
  const latestLabel = reached
    .filter((moment) => moment.round === latest)
    .map((moment) => moment.label)
    .join(" and ");

  const roundAt = (clientX: number) => {
    const box = wrap.current!.getBoundingClientRect();
    const ratio = (clientX - box.left - PAD.left) / inner.width;
    return Math.min(rounds, Math.max(1, Math.round(ratio * (rounds - 1)) + 1));
  };
  const hoverMid = hover !== null ? mids[hover - 1] : null;
  const hoverControl = hover !== null && control ? control[hover - 1] : null;

  return (
    <figure
      className={`chart${compact ? " is-compact" : ""}`}
      data-testid="chart"
      data-drawn={lastRound}
      data-compact={compact}
    >
      <figcaption>
        <div className="chart-head">
          <h2>{compact ? "Mid price" : "Mid price, round by round"}</h2>
          {!compact && props.toggle}
          {props.expander}
        </div>
        <ul className="legend" hidden={compact}>
          <li>
            <i className="swatch swatch-price" />
            Mid price
          </li>
          <li>
            <i className="swatch swatch-fair" />
            Fair value, {benchmark.toFixed(1)}
          </li>
          {control && (
            <li data-testid="legend-control">
              <i className="swatch swatch-control" />
              Same market, no attacker
            </li>
          )}
        </ul>
      </figcaption>
      <div
        className="chart-plot"
        ref={wrap}
        onPointerMove={(event) => setHover(roundAt(event.clientX))}
        onPointerLeave={() => setHover(null)}
        onClick={(event) => onJump(roundAt(event.clientX))}
      >
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={`Price by round. Fair value is ${benchmark.toFixed(1)}.`}
        >
          <defs>
            <clipPath id={clip}>
              <rect className="chart-reveal" x={0} y={0} height={height} width={drawnTo} style={{ width: drawnTo }} />
            </clipPath>
          </defs>
          {attack && (
            <g data-testid="attack-band">
              <rect
                className="chart-attack"
                x={x(attack.from) - 4}
                y={PAD.top - PAD.band}
                width={x(attack.to) - x(attack.from) + 8}
                height={inner.height + PAD.band}
              />
              {!compact && (
                <text className="chart-band-label" x={x(attack.from) + 2} y={PAD.top - PAD.band + CAPTION_ROWS.band}>
                  The attack
                </text>
              )}
            </g>
          )}
          {niceTicks(low, high, PAD.tickStep).map((tick) => (
            <g key={tick}>
              <line className="chart-grid" x1={PAD.left} x2={PAD.left + inner.width} y1={y(tick)} y2={y(tick)} />
              <text className="chart-tick" x={PAD.left - 8} y={y(tick) + 4} textAnchor="end">
                {tick}
              </text>
            </g>
          ))}
          {X_TICKS.filter((tick) => tick <= rounds).map((tick) => (
            <text key={tick} className="chart-tick" x={x(tick)} y={height - 8} textAnchor="middle">
              {tick === 1 ? "Round 1" : tick}
            </text>
          ))}
          <line
            className="chart-fair"
            data-testid="fair-line"
            x1={PAD.left}
            x2={PAD.left + inner.width}
            y1={y(benchmark)}
            y2={y(benchmark)}
          />
          {control && <path className="chart-control" data-testid="ghost-line" d={path(control, x, y)} />}
          <path className="chart-price" data-testid="price-line" clipPath={`url(#${clip})`} d={path(drawn, x, y)} />
          {reached.map((moment) => (
            <circle
              key={moment.key}
              className="chart-moment"
              cx={x(moment.round)}
              cy={y(mids[moment.round - 1]!)}
              r={5}
            >
              <title>{`Round ${moment.round}: ${moment.label}`}</title>
            </circle>
          ))}
          {last !== null && (
            <g className="chart-dot-at" style={{ transform: `translate(${x(lastRound)}px, ${y(last)}px)` }}>
              <circle className="chart-dot" r={5} />
            </g>
          )}
          {phases.map((phase) => {
            // One caption at a time: the one for the phase being played.
            const on = round >= phase.from && round <= phase.to && (round > 1 || roundDone);
            const late = phase.from > rounds / 2;
            return phase.caption && !compact ? (
              <text
                key={phase.key}
                className={`chart-caption${on ? " is-on" : ""}`}
                data-testid={`caption-${phase.key}`}
                x={late ? x(phase.to) : x(phase.from) + 2}
                y={PAD.top - PAD.band + CAPTION_ROWS.phase}
                textAnchor={late ? "end" : "start"}
              >
                {phase.caption}
              </text>
            ) : null;
          })}
          {latest > 0 && !compact && (
            <text
              key={latest}
              className="chart-moment-label"
              data-testid="moment-label"
              x={x(latest) + (x(latest) < width * 0.45 ? 10 : -10)}
              // Beside the point when the point is close to the captions, above it otherwise.
              y={y(mids[latest - 1]!) + (y(mids[latest - 1]!) < PAD.top + LABEL_ROOM ? 4 : -10)}
              textAnchor={x(latest) < width * 0.45 ? "start" : "end"}
            >
              {latestLabel}
            </text>
          )}
          {hover !== null && (
            <line className="chart-cross" x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + inner.height} />
          )}
        </svg>
        {hover !== null && !compact && (
          <div
            className="chart-tip"
            style={{ left: Math.min(Math.max(x(hover), 70), width - 70) }}
            role="status"
          >
            <strong>Round {hover}</strong>
            <span>Mid price {hover <= shown ? price(hoverMid) : "not played yet"}</span>
            {control && <span>No attacker {price(hoverControl)}</span>}
          </div>
        )}
      </div>
    </figure>
  );
}
