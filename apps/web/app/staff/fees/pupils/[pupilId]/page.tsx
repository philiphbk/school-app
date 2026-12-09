import type { Metadata } from "next";

import { PupilAccount } from "./pupil-account";

export const metadata: Metadata = { title: "Pupil fees" };

export default async function PupilFeesPage({ params }: { params: Promise<{ pupilId: string }> }) {
  const { pupilId } = await params;
  return <PupilAccount pupilId={pupilId} />;
}
