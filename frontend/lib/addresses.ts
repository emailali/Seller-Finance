import type { NextConfig } from "next";

type Redirect = Awaited<ReturnType<NonNullable<NextConfig["redirects"]>>>[number];
type Rewrite = { source: string; destination: string; has: Redirect["has"] };

/** The pages behind the sign-in, next to the Overview at `/`. */
const APP_PAGES = ["advisor", "analytics", "fees", "payouts", "products", "uploads"];

/**
 * One server answers for the public pages (`site`) and the app (`app`). With two addresses, each page is found at one of them.
 * With the same address for both, as in development, the public page is at `/welcome` and nothing is redirected.
 */
export function addresses(site: string, app: string) {
  if (site === app) return { home: "/welcome", signIn: "/", redirects: [] as Redirect[], rewrites: [] as Rewrite[] };

  const at = (host: string) => [{ type: "host" as const, value: host.replaceAll(".", "\\.") }];
  const { hostname } = new URL(site);
  const onSite = at(hostname);
  const onApp = at(new URL(app).hostname);
  const move = (has: Redirect["has"], source: string, destination: string): Redirect => ({ has, source, destination, permanent: true });
  return {
    home: "/",
    signIn: `${app}/`,
    redirects: [
      move(at(`www.${hostname}`), "/welcome", `${site}/`),
      move(at(`www.${hostname}`), "/:path*", `${site}/:path*`),
      move(onSite, "/welcome", `${site}/`),
      move(onSite, `/:page(${APP_PAGES.join("|")})`, `${app}/:page`),
      move(onApp, "/welcome", `${site}/`),
      move(onApp, "/guides/:path*", `${site}/guides/:path*`),
      move(onApp, "/sitemap.xml", `${site}/sitemap.xml`),
    ],
    rewrites: [{ has: onSite, source: "/", destination: "/welcome" }],
  };
}
