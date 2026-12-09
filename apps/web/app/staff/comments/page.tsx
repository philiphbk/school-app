import type { Metadata } from "next";

import { CommentsEditor } from "./comments-editor";

export const metadata: Metadata = { title: "Report comments" };

export default async function CommentsPage({
  searchParams,
}: {
  searchParams: Promise<{ term?: string; class?: string }>;
}) {
  const { term, class: classId } = await searchParams;
  if (!term || !classId) return <p className="notice error">Choose a class from your marksheets.</p>;
  return <CommentsEditor termId={term} classId={classId} />;
}
