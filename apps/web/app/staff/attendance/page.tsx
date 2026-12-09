import type { Metadata } from "next";

import { AttendanceOverview } from "./attendance-overview";

export const metadata: Metadata = { title: "Attendance" };

export default function AttendancePage() {
  return <AttendanceOverview />;
}
