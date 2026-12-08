"use client";

import { useEffect, useState } from "react";

type Readiness = "checking" | "ready" | "unavailable";

const statusCopy: Record<Readiness, string> = {
  checking: "Checking the connection…",
  ready: "The API and database are reachable.",
  unavailable: "The workspace is temporarily unavailable. Check again in a moment.",
};

export function ReadinessStatus() {
  const [readiness, setReadiness] = useState<Readiness>("checking");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/readiness", { cache: "no-store", signal: controller.signal })
      .then((response) => {
        setReadiness(response.ok ? "ready" : "unavailable");
      })
      .catch(() => {
        if (!controller.signal.aborted) setReadiness("unavailable");
      });

    return () => controller.abort();
  }, [attempt]);

  return (
    <section className="status-card" aria-labelledby="status-title">
      <h2 id="status-title">Workspace connection</h2>
      <p role="status" data-readiness={readiness}>{statusCopy[readiness]}</p>
      <button
        type="button"
        disabled={readiness === "checking"}
        onClick={() => {
          setReadiness("checking");
          setAttempt((previous) => previous + 1);
        }}
      >
        Check again
      </button>
    </section>
  );
}
