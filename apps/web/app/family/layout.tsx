import type { ReactNode } from "react";
import { redirect } from "next/navigation";

import { SiteHeader } from "@/components/site-header";
import { requireMe } from "@/lib/server-api";

export default async function FamilyLayout({ children }: { children: ReactNode }) {
  const me = await requireMe("/family");
  if (!me.roles.includes("guardian")) redirect("/staff");
  return (
    <>
      <SiteHeader school={me.school.name} logoVersion={me.school.logo_version} userName={me.user.full_name} items={[{ href: "/family", label: "My children" }, { href: "/family/fees", label: "Fees" }]} />
      <main id="main" className="container">{children}</main>
    </>
  );
}
