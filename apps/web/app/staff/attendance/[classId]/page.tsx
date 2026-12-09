import type { Metadata } from "next";

import { Register } from "./register";

export const metadata: Metadata = { title: "Class register" };

export default async function RegisterPage({
  params,
  searchParams,
}: {
  params: Promise<{ classId: string }>;
  searchParams: Promise<{ term?: string; day?: string }>;
}) {
  const { classId } = await params;
  const { term, day } = await searchParams;
  return <Register classId={classId} termId={term ?? null} initialDay={day ?? null} />;
}
