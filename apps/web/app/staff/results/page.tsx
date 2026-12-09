import type { Metadata } from "next";

import { ResultsOverview } from "./results-overview";

export const metadata: Metadata = { title: "Results overview" };

export default function ResultsPage() {
  return <ResultsOverview />;
}
