import type { Metadata } from "next";

import { PublicHeader } from "@/components/public-header";

import { AcceptInvitation } from "./accept";

export const metadata: Metadata = { title: "Accept invitation" };

export default async function InvitePage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return (
    <>
      <PublicHeader />
      <main id="main" className="narrow">
        <AcceptInvitation token={token} />
      </main>
    </>
  );
}
