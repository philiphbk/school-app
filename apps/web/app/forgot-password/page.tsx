import type { Metadata } from "next";

import { PublicHeader } from "@/components/public-header";

import { ForgotPasswordForm } from "./forgot-form";

export const metadata: Metadata = { title: "Reset your password" };

export default function ForgotPasswordPage() {
  return (
    <>
      <PublicHeader />
      <main id="main" className="narrow stack-lg">
        <div>
          <h1>Reset your password</h1>
          <p className="lede">Enter the email address you sign in with. We’ll email you a link to choose a new password.</p>
        </div>
        <ForgotPasswordForm />
      </main>
    </>
  );
}
