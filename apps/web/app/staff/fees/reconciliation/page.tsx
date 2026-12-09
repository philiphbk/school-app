import type { Metadata } from "next";

import { Reconciliation } from "./reconciliation";

export const metadata: Metadata = { title: "Online payments" };

export default function ReconciliationPage() {
  return <Reconciliation />;
}
