import type { Metadata } from "next";

import { ReadinessStatus } from "../readiness-status";

export const metadata: Metadata = { title: "Service status" };

export default function StatusPage() {
  return (
    <main id="main" className="narrow stack">
      <h1>Service status</h1>
      <p className="muted">Checks whether the workspace can reach the school database.</p>
      <ReadinessStatus />
    </main>
  );
}
