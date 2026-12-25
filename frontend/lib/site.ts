import { addresses } from "./addresses";

const address = (value: string | undefined, standard: string) => (value || standard).replace(/\/+$/, "");

/** The public pages, as search engines and messengers show them. */
export const SITE_URL = address(process.env.NEXT_PUBLIC_SITE_URL, "https://ledgerpulse.org");
/** The app behind the sign-in. The same address as above in development. */
export const APP_URL = address(process.env.NEXT_PUBLIC_APP_URL, "https://app.ledgerpulse.org");

export const { home: HOME, signIn: SIGN_IN, redirects: REDIRECTS, rewrites: REWRITES, headers: HEADERS } = addresses(SITE_URL, APP_URL);

const PERSONAL = /@(gmail|googlemail|outlook|hotmail|live|msn|yahoo|ymail|icloud|me|mac|aol|proton|protonmail|gmx)\.[a-z.]+$/i;

/** The address goes to everyone who opens the page, so a personal mailbox set by mistake is left out. */
export function publicAddress(value: string | undefined): string | null {
  const address = value?.trim() ?? "";
  if (!/^[^\s@<>?&]+@[^\s@<>?&]+\.[^\s@<>?&]+$/.test(address)) return null;
  return PERSONAL.test(address) ? null : address;
}

/** Null until NEXT_PUBLIC_CONTACT_EMAIL is set. The form works without it. */
export const CONTACT_EMAIL = publicAddress(process.env.NEXT_PUBLIC_CONTACT_EMAIL);

/** The words are the product owner's. No prices are shown, and nothing here promises what a package holds. */
export const PLANS = [
  { name: "Starter", line: "Cheaper than one missed Amazon.ae fee" },
  { name: "Growth", line: "Less than a single bad Noon payout" },
  { name: "Scale", line: "Pays for itself the first time it catches a leak" },
] as const;
