import type { Metadata } from "next";

import { MarksheetList } from "./marksheet-list";

export const metadata: Metadata = { title: "My marksheets" };

export default function MarksheetsPage() {
  return <MarksheetList />;
}
