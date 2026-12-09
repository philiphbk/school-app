import type { Metadata } from "next";

import { ClassFees } from "./class-fees";

export const metadata: Metadata = { title: "Class fees" };

export default async function ClassFeesPage({
  params,
  searchParams,
}: {
  params: Promise<{ classId: string }>;
  searchParams: Promise<{ term?: string }>;
}) {
  const { classId } = await params;
  const { term } = await searchParams;
  return <ClassFees classId={classId} termId={term ?? null} />;
}
