import { lazy, Suspense, useEffect } from "react";
import { Gallery } from "./Gallery";
import { loadIndex, useHashRoute, useLoaded } from "./lib";

// Three.js is only needed on a run page, so it loads with that page.
const Run = lazy(() => import("./Run").then((module) => ({ default: module.Run })));

export function App() {
  const route = useHashRoute();
  const index = useLoaded(loadIndex, "index");
  useEffect(() => {
    // Newer browsers return a promise from scrollTo; an effect must not.
    void window.scrollTo(0, 0);
  }, [route]);

  if (index.error) {
    return (
      <main className="page">
        <p className="notice">
          The recordings could not be loaded. Check your connection and reload the page.
        </p>
      </main>
    );
  }
  if (!index.data) {
    return (
      <main className="page">
        <p className="notice">Loading…</p>
      </main>
    );
  }
  const match = /^\/run\/([\w-]+)$/.exec(route);
  const entry = match && index.data.sessions.find((session) => session.cell === match[1] && session.card);
  if (match && !entry) {
    return (
      <main className="page">
        <p className="notice">There is no recording at this address.</p>
        <a href="#/">See all sessions</a>
      </main>
    );
  }
  if (entry) {
    return (
      <Suspense
        fallback={
          <main className="page">
            <p className="notice">Loading the trading floor…</p>
          </main>
        }
      >
        <Run index={index.data} entry={entry} />
      </Suspense>
    );
  }
  return <Gallery index={index.data} />;
}
