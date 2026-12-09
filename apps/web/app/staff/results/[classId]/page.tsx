import type { Metadata } from "next";

import { ClassReview } from "./class-review";

export const metadata: Metadata = { title: "Review class" };

export default async function ReviewPage({
  params,
  searchParams,
}: {
  params: Promise<{ classId: string }>;
  searchParams: Promise<{ term?: string }>;
}) {
  const { classId } = await params;
  const { term } = await searchParams;
  if (!term) return <p className="notice error">Open this class from the results overview.</p>;
  return <ClassReview classId={classId} termId={term} />;
}
