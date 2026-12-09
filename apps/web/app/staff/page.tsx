import { redirect } from "next/navigation";

import { homeFor, requireMe } from "@/lib/server-api";

export default async function StaffHome() {
  redirect(homeFor(await requireMe("/staff")));
}
