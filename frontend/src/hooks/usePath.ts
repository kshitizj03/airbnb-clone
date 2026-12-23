"use client";

import { usePathname } from "next/navigation";

/**
 * usePathname, except that the home page is always "/". When Vercel refreshes the static home page, the
 * server sees "/index" there, so the header came out wrong (https://github.com/vercel/next.js/issues/95648).
 */
export function usePath(): string {
  const pathname = usePathname();
  return pathname === "/index" ? "/" : pathname;
}
