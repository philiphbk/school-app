import { redirect } from "next/navigation";

import { homeFor, serverApi } from "@/lib/server-api";
import type { Me } from "@/lib/types";

export default async function Home() {
  const { data } = await serverApi<Me>("/auth/me");
  redirect(data ? homeFor(data) : "/sign-in");
}
