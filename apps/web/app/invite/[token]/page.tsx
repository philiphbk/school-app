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
            <img className="brand-mark" src="/gisl-logo.png" alt="" width={48} height={48} />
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
