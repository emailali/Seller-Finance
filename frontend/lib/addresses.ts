import type { NextConfig } from "next";

type Redirect = Awaited<ReturnType<NonNullable<NextConfig["redirects"]>>>[number];
type Header = Awaited<ReturnType<NonNullable<NextConfig["headers"]>>>[number];
type Rewrite = { source: string; destination: string; has: Redirect["has"] };
type Visitor = Pick<Redirect, "has" | "missing">;

/** The pages behind the sign-in, next to the Overview at `/`. */
const APP_PAGES = ["advisor", "analytics", "fees", "payouts", "products", "set-password", "uploads"];

/**
 * One server answers for the public pages (`site`) and the app (`app`). With two addresses, each page is found at one of them.
 * With the same address for both, as in development, the public page is at `/welcome` and nothing is redirected.
 *
 * Search engines must find one copy of each public page, so every other address of the server, such as the one that the host
 * gives it, sends them to `site` and says `noindex` for the rest. Every move is a 301 and takes one step, also with a slash
 * at the end, so Next.js must not remove that slash first (`skipTrailingSlashRedirect`).
 */
export function addresses(site: string, app: string) {
  if (site === app) return { home: "/welcome", signIn: "/", redirects: [] as Redirect[], rewrites: [] as Rewrite[], headers: [] as Header[] };

  const at = (host: string) => [{ type: "host" as const, value: host.replaceAll(".", "\\.") }];
  const { hostname } = new URL(site);
  const onSite: Visitor = { has: at(hostname) };
  const onWww: Visitor = { has: at(`www.${hostname}`) };
  const elsewhere: Visitor = { missing: at(hostname) };
  const move = (visitor: Visitor, source: string, destination: string): Redirect[] =>
    [source, `${source}/`].map((path) => ({ ...visitor, source: path, destination, statusCode: 301 }));
  return {
    home: "/",
    signIn: `${app}/`,
    redirects: [
      ...move({}, "/welcome", `${site}/`),
      ...move(onWww, "/:path*", `${site}/:path*`),
      ...move(onSite, `/:page(${APP_PAGES.join("|")})`, `${app}/:page`),
      ...move(elsewhere, "/guides", `${site}/guides`),
      ...move(elsewhere, "/guides/:path+", `${site}/guides/:path+`),
      ...move(elsewhere, "/sitemap.xml", `${site}/sitemap.xml`),
      { source: "/:path+/", destination: "/:path+", statusCode: 301 },
    ],
    rewrites: [{ ...onSite, source: "/", destination: "/welcome" }] as Rewrite[],
    headers: [
      { ...elsewhere, source: "/:path((?!welcome|guides|sitemap|robots|_next).*)", headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }] },
    ],
  };
}
