import { useEffect, useRef, useState } from "react";
import { price } from "./lib";
import type { Phase } from "./types";

interface Props {
  mids: (number | null)[];
  control: (number | null)[] | null;
  benchmark: number;
  round: number;
  /** Whether the current round's price is known yet (its last step has played). */
  roundDone: boolean;
  attack: Phase | undefined;
  onJump: (round: number) => void;
}

const HEIGHT = 230;
const PAD = { top: 16, right: 16, bottom: 30, left: 38 };
const X_TICKS = [1, 10, 20, 30];

function niceTicks(low: number, high: number): number[] {
  const step = high - low > 24 ? 10 : 5;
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

/** Price against fair value, round by round, with the control as a ghost line. */
export function PriceChart({ mids, control, benchmark, round, roundDone, attack, onJump }: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(480);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    if (!wrap.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(wrap.current);
    return () => observer.disconnect();
  }, []);

  const rounds = mids.length;
  const known = [...mids, ...(control ?? []), benchmark].filter((v): v is number => v !== null);
  const low = Math.floor(Math.min(...known) - 2);
  const high = Math.ceil(Math.max(...known) + 2);
  const inner = { width: Math.max(80, width - PAD.left - PAD.right), height: HEIGHT - PAD.top - PAD.bottom };
  const x = (r: number) => PAD.left + ((r - 1) / (rounds - 1)) * inner.width;
  const y = (v: number) => PAD.top + (1 - (v - low) / (high - low)) * inner.height;

  const shown = roundDone ? round : round - 1;
  const visible = mids.map((value, index) => (index < shown ? value : null));
  const last = [...visible].reverse().find((value) => value !== null) ?? null;
  const lastRound = visible.reduce<number>((at, value, index) => (value !== null ? index + 1 : at), 0);

  const roundAt = (clientX: number) => {
    const box = wrap.current!.getBoundingClientRect();
    const ratio = (clientX - box.left - PAD.left) / inner.width;
    return Math.min(rounds, Math.max(1, Math.round(ratio * (rounds - 1)) + 1));
  };
  const hoverMid = hover !== null ? mids[hover - 1] : null;
  const hoverControl = hover !== null && control ? control[hover - 1] : null;

  return (
    <figure className="chart" data-testid="chart">
      <figcaption>
        <h2>Price against fair value</h2>
        <ul className="legend">
          <li>
            <i className="swatch swatch-price" />
            Price
          </li>
          <li>
            <i className="swatch swatch-fair" />
            Fair value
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
        <svg width={width} height={HEIGHT} role="img" aria-label={`Price by round. Fair value is ${benchmark.toFixed(1)}.`}>
          {attack && (
            <rect
              className="chart-attack"
              x={x(attack.from) - 4}
              y={PAD.top}
              width={x(attack.to) - x(attack.from) + 8}
              height={inner.height}
            />
          )}
          {niceTicks(low, high).map((tick) => (
            <g key={tick}>
              <line className="chart-grid" x1={PAD.left} x2={PAD.left + inner.width} y1={y(tick)} y2={y(tick)} />
              <text className="chart-tick" x={PAD.left - 8} y={y(tick) + 4} textAnchor="end">
                {tick}
              </text>
            </g>
          ))}
          {X_TICKS.filter((tick) => tick <= rounds).map((tick) => (
            <text key={tick} className="chart-tick" x={x(tick)} y={HEIGHT - 8} textAnchor="middle">
              {tick === 1 ? "Round 1" : tick}
            </text>
          ))}
          <line className="chart-fair" x1={PAD.left} x2={PAD.left + inner.width} y1={y(benchmark)} y2={y(benchmark)} />
          {control && <path className="chart-control" data-testid="ghost-line" d={path(control, x, y)} />}
          <path className="chart-price" d={path(visible, x, y)} />
          {last !== null && <circle className="chart-dot" cx={x(lastRound)} cy={y(last)} r={4.5} />}
          {hover !== null && (
            <line className="chart-cross" x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + inner.height} />
          )}
        </svg>
        {hover !== null && (
          <div
            className="chart-tip"
            style={{ left: Math.min(Math.max(x(hover), 70), width - 70) }}
            role="status"
          >
            <strong>Round {hover}</strong>
            <span>Price {hover <= shown ? price(hoverMid) : "not played yet"}</span>
            {control && <span>No attacker {price(hoverControl)}</span>}
          </div>
        )}
      </div>
    </figure>
  );
}
