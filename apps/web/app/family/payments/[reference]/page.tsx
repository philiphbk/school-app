import type { Metadata } from "next";

import { PaymentReturn } from "./payment-return";

export const metadata: Metadata = { title: "Payment" };

export default async function PaymentReturnPage({ params }: { params: Promise<{ reference: string }> }) {
  const { reference } = await params;
  return <PaymentReturn reference={reference} />;
}
