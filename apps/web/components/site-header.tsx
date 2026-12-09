"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { api } from "@/lib/api";

export type NavItem = { href: string; label: string };

export function SiteHeader({ school, userName, items }: { school: string; userName: string; items: NavItem[] }) {
  const pathname = usePathname();
  async function signOut() {
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      window.location.assign("/sign-in");
    }
  }
  return (
    <header className="site-header">
      <div className="container">
        <Link className="brand" href="/">
          <img className="brand-mark" src="/gisl-logo.png" alt="" width={48} height={48} />
          <span>{school}</span>
        </Link>
        <nav className="site-nav" aria-label="Main">
          {items.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              aria-current={pathname === item.href || pathname.startsWith(item.href + "/") ? "page" : undefined}
            >
              {item.label}
            </Link>
          ))}
          <Link href="/account" aria-current={pathname === "/account" ? "page" : undefined}>
            <span className="visually-hidden">Account for </span>
            {userName}
          </Link>
          <button type="button" className="link" style={{ color: "#f6e7e2" }} onClick={signOut}>
            Sign out
          </button>
        </nav>
      </div>
    </header>
  );
}
