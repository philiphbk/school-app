import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { homeFor, serverApi } from "@/lib/server-api";
import type { Me } from "@/lib/types";

import { SignInForm } from "./sign-in-form";

export const metadata: Metadata = { title: "Sign in" };

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ next?: string }> }) {
  const { next } = await searchParams;
  const { data } = await serverApi<Me>("/auth/me");
  const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : undefined;
  if (data) redirect(safeNext ?? homeFor(data));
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
      <main id="main" className="narrow stack-lg">
        <div>
          <h1>Sign in</h1>
          <p className="lede">Use the email address your school registered for you.</p>
        </div>
        <SignInForm next={safeNext} />
      </main>
    </>
  );
}
