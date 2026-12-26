/** What the address of a page says about a link from an email. The token is a secret until a password is chosen with it. */
export type AuthLink = { token: string } | { problem: "used" | "elsewhere" };

/**
 * There are four kinds of link:
 * - ours, with the token behind the #,
 * - one from a template in Supabase with `?token_hash=`,
 * - one from Supabase's own emails, which uses the link up and then leads here with `#access_token=`, or with `#error=`,
 * - one with `?code=`. Only the program that asked for it can use it, and this app never asks for one.
 */
export function readAuthLink({ hash, search }: Pick<Location, "hash" | "search">): AuthLink | null {
  const behind = hash.slice(1);
  const query = new URLSearchParams(search);
  const parts = new URLSearchParams(behind);
  const token = parts.get("access_token") ?? parts.get("token_hash") ?? query.get("token_hash");
  if (token) return { token };
  if (parts.has("error") || parts.has("error_code") || query.has("error") || query.has("error_code")) return { problem: "used" };
  if (query.has("code")) return { problem: "elsewhere" };
  return /^[\w.-]{20,}$/.test(behind) ? { token: behind } : null;
}
