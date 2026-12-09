import type { Metadata } from "next";

import { PupilRecord } from "./pupil-record";

export const metadata: Metadata = { title: "Pupil" };

export default async function PupilPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <PupilRecord id={id} />;
}
