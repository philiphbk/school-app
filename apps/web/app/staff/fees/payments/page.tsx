import type { Metadata } from "next";

import { PaymentsReceived } from "./payments-received";

export const metadata: Metadata = { title: "Payments received" };

export default function PaymentsPage() {
  return <PaymentsReceived />;
}
