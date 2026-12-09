import type { Metadata } from "next";

import { SiteHeader } from "@/components/site-header";
import { isStaff, requireMe } from "@/lib/server-api";
import { ROLE_LABEL } from "@/lib/format";

import { PasswordForm } from "./password-form";

export const metadata: Metadata = { title: "Account" };

export default async function AccountPage() {
  const me = await requireMe("/account");
  const items = isStaff(me) ? [{ href: "/staff", label: "Workspace" }] : [{ href: "/family", label: "My children" }];
  return (
    <>
      <SiteHeader school={me.school.name} logoVersion={me.school.logo_version} userName={me.user.full_name} items={items} />
      <main id="main" className="narrow stack-lg">
        <div>
          <h1>Your account</h1>
          <p className="lede">
            {me.user.email} · {me.roles.map((r) => ROLE_LABEL[r]).join(", ")}
          </p>
        </div>
        <PasswordForm />
      </main>
    </>
  );
}
