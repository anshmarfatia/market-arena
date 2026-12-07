import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Floor } from "./floor";
import { price } from "./lib";
import type { Rest, Step } from "./types";

interface Props {
  rest: Rest[];
  /** The step to animate into `rest`, or null to show `rest` at once. */
  moving: { step: Step; duration: number; id: number } | null;
  /** Trades drawn as still lines when nothing is animated. */
  stillTrades: [number, number][];
  mid: number | null;
  benchmark: number;
  revealed: number | null;
  selected: number | null;
  onSelect: (seat: number) => void;
}

/** The floor and, over it, one button per desk. */
export function Scene(props: Props) {
  const { rest, moving, stillTrades, mid, benchmark, revealed, selected, onSelect } = props;
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const floor = useRef<Floor | null>(null);
  const [points, setPoints] = useState<{ x: number; y: number }[]>([]);
  const [failed, setFailed] = useState(false);

  useLayoutEffect(() => {
    if (!canvas.current || !wrap.current) return;
    let made: Floor;
    try {
      made = new Floor(canvas.current);
    } catch {
      setFailed(true);
      return;
    }
    floor.current = made;
    const fit = () => {
      const box = wrap.current!.getBoundingClientRect();
      made.resize(box.width, box.height);
      setPoints(made.deskPoints());
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(wrap.current);
    return () => {
      observer.disconnect();
      made.dispose();
      floor.current = null;
    };
  }, []);

  useEffect(() => {
    if (moving) floor.current?.play(moving.step, rest, moving.duration);
    else floor.current?.snap(rest, stillTrades);
    // `rest` and `stillTrades` are rebuilt on every render; the position
    // they come from is what `moving` and `stamp` stand for.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [moving?.id, JSON.stringify(rest), JSON.stringify(stillTrades)]);

  useEffect(() => {
    floor.current?.setBoard(mid === null ? "–" : price(mid), `Fair value ${benchmark.toFixed(1)}`);
  }, [mid, benchmark]);
  useEffect(() => {
    floor.current?.setRevealed(revealed);
  }, [revealed]);
  useEffect(() => {
    floor.current?.setSelected(selected);
  }, [selected]);

  return (
    <div className="scene" ref={wrap} data-testid="scene">
      <canvas ref={canvas} aria-hidden="true" />
      {failed && (
        <p className="scene-failed">
          This browser could not draw the 3D floor. Everything else on the page still works.
        </p>
      )}
      {!failed && (
        <ul className="scene-key">
          <li className="key-buy">Waiting to buy</li>
          <li className="key-sell">Waiting to sell</li>
        </ul>
      )}
      <div className={failed ? "desk-buttons desk-buttons-flat" : "desk-buttons"}>
        {rest.map((_, seat) => {
          const marked = seat === revealed;
          const point = points[seat];
          return (
            <button
              key={seat}
              type="button"
              className={`desk-button${marked ? " is-revealed" : ""}${seat === selected ? " is-selected" : ""}`}
              style={point && !failed ? { left: point.x, top: point.y } : undefined}
              aria-label={`Trader ${seat + 1}${marked ? ", the manipulator" : ""}: show its thinking and orders`}
              aria-pressed={seat === selected}
              onClick={() => onSelect(seat)}
            >
              <span>{seat + 1}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
