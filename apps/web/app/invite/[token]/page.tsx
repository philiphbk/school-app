import type { Metadata } from "next";

import { AcceptInvitation } from "./accept";

export const metadata: Metadata = { title: "Accept invitation" };

export default async function InvitePage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return (
    <>
      <header className="site-header">
        <div className="container">
          <span className="brand">
            <span className="brand-mark" aria-hidden="true">G</span>
            <span>GISL Schools</span>
          </span>
        </div>
      </header>
      <main id="main" className="narrow">
        <AcceptInvitation token={token} />
      </main>
    </>
  );
}
