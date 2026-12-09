import type { Metadata } from "next";

import { FeesOverview } from "./fees-overview";

export const metadata: Metadata = { title: "Fees" };

export default function FeesPage() {
  return <FeesOverview />;
}
