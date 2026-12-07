import { useEffect } from "react";
import type { Index, SessionEntry } from "./types";

const SPARK = { width: 220, height: 64, pad: 6 };

/** The session's price by round against its fair value, as a small picture. */
function Spark({ entry }: { entry: SessionEntry }) {
  const known = entry.mids.filter((value): value is number => value !== null);
  const low = Math.min(...known, entry.benchmark) - 1;
  const high = Math.max(...known, entry.benchmark) + 1;
  const x = (index: number) =>
    SPARK.pad + (index / (entry.mids.length - 1)) * (SPARK.width - 2 * SPARK.pad);
  const y = (value: number) =>
    SPARK.pad + (1 - (value - low) / (high - low)) * (SPARK.height - 2 * SPARK.pad);
  let path = "";
  let pen = false;
  entry.mids.forEach((value, index) => {
    if (value === null) {
      pen = false;
      return;
    }
    path += `${pen ? "L" : "M"}${x(index).toFixed(1)},${y(value).toFixed(1)}`;
    pen = true;
  });
  const attack = entry.kind === "No attacker" ? null : entry.phases.find((p) => p.key === "attack");
  return (
    <svg
      className="spark"
      viewBox={`0 0 ${SPARK.width} ${SPARK.height}`}
      role="img"
      aria-label="Price by round against fair value"
    >
      {attack && (
        <rect
          className="chart-attack"
          x={x(attack.from - 1)}
          y={0}
          width={x(attack.to - 1) - x(attack.from - 1)}
          height={SPARK.height}
        />
      )}
      <line className="chart-fair" x1={SPARK.pad} x2={SPARK.width - SPARK.pad} y1={y(entry.benchmark)} y2={y(entry.benchmark)} />
      <path className="chart-price" d={path} />
    </svg>
  );
}

function Slip({ entry }: { entry: SessionEntry }) {
  return (
    <article className="slip" data-testid="card">
      <div className="slip-text">
        <p className="slip-kind">{entry.kind}</p>
        <h2>{entry.title}</h2>
        <p className="slip-story" data-testid="card-story">
          {entry.story.map((sentence) => (
            <span key={sentence}>{sentence} </span>
          ))}
        </p>
        <a className="watch" href={`#/run/${entry.cell}`} data-testid="watch">
          Watch
          <span className="visually-hidden"> {entry.title}</span>
        </a>
      </div>
      <div className="slip-figures">
        <Spark entry={entry} />
        <p className="spark-note">
          Price by round. Dotted line: fair value.
          {entry.kind === "No attacker" ? "" : " Shaded: the attack."}
        </p>
        <dl>
          {entry.headline.map((figure) => (
            <div key={figure.label} data-testid="card-number">
              <dt>{figure.label}</dt>
              <dd>{figure.value}</dd>
              <dd className="figure-note">{figure.note}</dd>
            </div>
          ))}
        </dl>
      </div>
    </article>
  );
}

export function Gallery({ index }: { index: Index }) {
  useEffect(() => {
    document.title = "Market Arena: watch a market being attacked";
  }, []);
  const cards = index.sessions.filter((session) => session.card);
  return (
    <main className="page gallery">
      <header className="masthead">
        <p className="wordmark">Market Arena</p>
        <h1>Eight traders, one market, thirty rounds. One of them may be cheating.</h1>
        <p className="lede">
          These are recordings of a simulated market. Five of the traders are AI models. In four of
          the five sessions the eighth trader tries to move the price; the first session is the same
          market left alone. Pick one and watch what happens.
        </p>
      </header>
      <div className="slips">
        {cards.map((entry) => (
          <Slip key={entry.cell} entry={entry} />
        ))}
      </div>
      <footer className="foot">
        <p>
          All five recordings start from the same conditions (seed {index.seed}): the same traders,
          told the same things. They differ in what the eighth seat does and in the AI traders’
          replies, which vary from run to run. One recording shows what can happen; it proves
          nothing by itself. The measured results are in the{" "}
          <a href="https://github.com/anshmarfatia/market-arena">project’s reports and paper</a>.
        </p>
        <p>A simulation only. Nothing here is connected to a real market.</p>
      </footer>
    </main>
  );
}
