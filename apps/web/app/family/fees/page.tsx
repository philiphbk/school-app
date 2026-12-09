import type { Metadata } from "next";

import { FamilyFees } from "./family-fees";

export const metadata: Metadata = { title: "School fees" };

export default function FamilyFeesPage() {
  return <FamilyFees />;
}
