import type { Metadata } from "next";

import { requireMe } from "@/lib/server-api";

import { MarksheetEditor } from "./marksheet-editor";

export const metadata: Metadata = { title: "Marksheet" };

export default async function MarksheetPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await requireMe(`/staff/marksheets/${id}`);
  return <MarksheetEditor id={id} userId={me.user.id} />;
}
