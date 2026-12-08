import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Floor, type Focus } from "./floor";
import { KIND_NAMES, againstFair, price, type TraderKind } from "./lib";
import type { Rest, Step } from "./types";

interface Props {
  rest: Rest[];
  /** The step to animate into `rest`, or null to show `rest` at once. */
  moving: { step: Step; duration: number; id: number } | null;
  /** Trades drawn as still lines when nothing is animated. */
  stillTrades: [number, number][];
  mid: number | null;
  benchmark: number;
  /** The lowest and highest prices the column in the middle can show. */
  range: { low: number; high: number };
  /** The kind of trader in each seat; "empty" for a seat nobody sits in. */
  kinds: TraderKind[];
  /** Whether the attack is on in the round on show. */
  attackLight: boolean;
  focus: Focus;
  reduced: boolean;
  revealed: number | null;
  selected: number | null;
  onSelect: (seat: number) => void;
  /** Controls drawn over the corner of the scene. */
  children?: ReactNode;
}

/** The floor and, over it, one numbered button per trader. */
export function Scene(props: Props) {
  const { rest, moving, stillTrades, mid, benchmark, range, kinds, revealed, selected, onSelect } = props;
  const empty = kinds.map((kind) => kind === "empty");
  const legend = (["ai", "trend", "program", "attacker"] as const).filter((kind) => kinds.includes(kind));
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const floor = useRef<Floor | null>(null);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const [failed, setFailed] = useState(false);
  // On a phone the legend is behind a button; CSS shows it always on a wide screen.
  const [legendOpen, setLegendOpen] = useState(false);

  useLayoutEffect(() => {
    if (!canvas.current || !wrap.current) return;
    let made: Floor;
    try {
      made = new Floor(canvas.current, {
        motion: !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
        coarse: window.matchMedia("(pointer: coarse)").matches,
      });
    } catch {
      setFailed(true);
      return;
    }
    floor.current = made;
    // The labels follow the camera without a React render per frame.
    made.onLayout = (points) => {
      points.forEach((point, seat) => {
        const button = buttons.current[seat];
        if (button) button.style.transform = `translate(${Math.round(point.x)}px, ${Math.round(point.y)}px)`;
      });
    };
    const fit = () => {
      const box = wrap.current!.getBoundingClientRect();
      made.resize(box.width, box.height);
    };
    fit();
    const sized = new ResizeObserver(fit);
    sized.observe(wrap.current);
    const seen = new IntersectionObserver(([entry]) => made.setVisible(entry.isIntersecting));
    seen.observe(wrap.current);
    return () => {
      sized.disconnect();
      seen.disconnect();
      made.dispose();
      floor.current = null;
    };
  }, []);

  useEffect(() => {
    floor.current?.setMotion(!props.reduced);
  }, [props.reduced]);

  useEffect(() => {
    if (moving) floor.current?.play(moving.step, rest, moving.duration);
    else floor.current?.snap(rest, stillTrades);
    // `rest` and `stillTrades` are rebuilt on every render; the position
    // they come from is what `moving` and the two strings stand for.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [moving?.id, JSON.stringify(rest), JSON.stringify(stillTrades)]);

  useEffect(() => {
    floor.current?.setScale(range.low, range.high, benchmark, `Fair value ${benchmark.toFixed(1)}`);
  }, [range.low, range.high, benchmark]);
  useEffect(() => {
    floor.current?.setPrice(mid, mid === null ? "–" : price(mid), againstFair(mid, benchmark));
  }, [mid, benchmark]);
  useEffect(() => {
    floor.current?.setEmpty(empty);
    floor.current?.setKinds(kinds);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kinds.join()]);
  useEffect(() => {
    floor.current?.setAttackLight(props.attackLight);
  }, [props.attackLight]);
  useEffect(() => {
    floor.current?.setFocus(props.focus);
  }, [props.focus]);
  useEffect(() => {
    floor.current?.setRevealed(revealed);
  }, [revealed]);
  useEffect(() => {
    floor.current?.setSelected(selected);
  }, [selected]);

  return (
    <div
      className={`scene${props.attackLight ? " is-attack" : ""}`}
      data-testid="scene"
      data-focus={props.focus === null ? "room" : String(props.focus)}
    >
      <div className="scene-view" ref={wrap}>
        <canvas ref={canvas} aria-hidden="true" />
        {failed && (
          <p className="scene-failed">
            This browser could not draw the 3D floor. Price now: {mid === null ? "none yet" : price(mid)}.
            Everything else on the page still works.
          </p>
        )}
        <div className={failed ? "seat-buttons seat-buttons-flat" : "seat-buttons"}>
          {rest.map((_, seat) => {
            const marked = seat === revealed;
            return (
              <button
                key={seat}
                ref={(node) => {
                  buttons.current[seat] = node;
                }}
                type="button"
                className={`seat-button${marked ? " is-revealed" : ""}${seat === selected ? " is-selected" : ""}${empty[seat] ? " is-empty" : ` kind-${kinds[seat]}`}`}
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
      <div className="scene-bar">
        <button
          type="button"
          className="legend-toggle"
          aria-expanded={legendOpen}
          aria-controls="scene-legend"
          onClick={() => setLegendOpen(!legendOpen)}
          data-testid="legend-toggle"
        >
          Legend
        </button>
        <div className="scene-legend" id="scene-legend" data-open={legendOpen}>
          <ul className="scene-key" data-testid="kind-legend" aria-label="Kinds of trader">
            {legend.map((kind) => (
              <li key={kind} className={`key-kind kind-${kind}`}>
                {KIND_NAMES[kind]}
              </li>
            ))}
          </ul>
          <ul className="scene-key" aria-label="Offers on the table">
            <li className="key-buy">Offer to buy</li>
            <li className="key-sell">Offer to sell</li>
          </ul>
        </div>
        {props.children}
      </div>
    </div>
  );
}
