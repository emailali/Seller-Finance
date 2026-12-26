"use client";

import { useEffect } from "react";
import { readAuthLink } from "@/lib/auth-link";
import { APP_URL, SITE_URL } from "@/lib/site";

const PAGE = "/set-password";

/**
 * Supabase leads to the front page when a link names no page, or one that its settings do not allow. Without this, someone
 * who was invited would see a sign-in form there and have no password for it.
 */
export function AuthLinkCatcher() {
  useEffect(() => {
    const send = () => {
      const { hash, search, pathname, origin } = window.location;
      // A plain #word on another page is a place on that page, so only what Supabase writes counts here.
      if (pathname === PAGE || !/[#&?](access_token|token_hash|error_code|code)=/.test(search + hash)) return;
      if (readAuthLink({ hash, search })) go(`${origin === SITE_URL ? APP_URL : origin}${PAGE}${search}${hash}`);
    };
    send();
    window.addEventListener("hashchange", send);
    return () => window.removeEventListener("hashchange", send);
  }, []);
  return null;
}

/** Replaces the page, so that the token is not left in the history. */
const go = (address: string) => window.location.replace(address);
