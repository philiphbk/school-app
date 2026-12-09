import type { Metadata } from "next";

import { MarksheetEditor } from "./marksheet-editor";

export const metadata: Metadata = { title: "Marksheet" };

export default async function MarksheetPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <MarksheetEditor id={id} />;
}
