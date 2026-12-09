"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { Me, Role } from "@/lib/types";

/** The signed-in user, for showing or hiding actions. The API enforces access. */
export function useMe(): { me: Me | null; has: (...roles: Role[]) => boolean } {
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => {
    api<Me>("/auth/me").then(setMe).catch(() => setMe(null));
  }, []);
  return { me, has: (...roles) => !!me && me.roles.some((r) => roles.includes(r)) };
}
