import type { ReactNode } from "react";
import { redirect } from "next/navigation";

import { SiteHeader, type NavItem } from "@/components/site-header";
import { isStaff, requireMe } from "@/lib/server-api";

export default async function StaffLayout({ children }: { children: ReactNode }) {
  const me = await requireMe("/staff");
  if (!isStaff(me)) redirect("/family");
  const has = (...roles: string[]) => me.roles.some((r) => roles.includes(r));
  const items: NavItem[] = [];
  if (has("admin", "coordinator", "approver")) items.push({ href: "/staff/results", label: "Results overview" });
  if (has("teacher", "admin", "coordinator")) items.push({ href: "/staff/marksheets", label: "Marksheets" });
  if (has("admin", "coordinator", "approver", "teacher")) items.push({ href: "/staff/attendance", label: "Attendance" });
  if (has("admin", "bursar")) items.push({ href: "/staff/fees", label: "Fees" });
  if (has("admin", "coordinator")) items.push({ href: "/staff/setup", label: "Setup" });
  if (has("admin", "coordinator")) items.push({ href: "/staff/promotion", label: "Promotion" });
  return (
    <>
      <SiteHeader school={me.school.name} logoVersion={me.school.logo_version} userName={me.user.full_name} items={items} />
      <main id="main" className="container">{children}</main>
    </>
  );
}
