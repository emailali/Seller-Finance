import type { NextConfig } from "next";
import { securityHeaders } from "./lib/security-headers";
import { HEADERS, REDIRECTS, REWRITES } from "./lib/site";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // Render sets the first one. It names the version in an issue report.
  env: { NEXT_PUBLIC_BUILD: process.env.RENDER_GIT_COMMIT ?? process.env.GITHUB_SHA ?? "" },
  redirects: async () => REDIRECTS,
  // The redirects do it in one step together with the address. In development there are none.
  skipTrailingSlashRedirect: REDIRECTS.length > 0,
  // Before the pages, because the Overview of the app is at the same path.
  rewrites: async () => ({ beforeFiles: REWRITES, afterFiles: [], fallback: [] }),
  async headers() {
    return [...HEADERS, {
      // A download, not a page to find in a search.
      source: "/sample-amazon-settlement.csv",
      headers: [{ key: "X-Robots-Tag", value: "noindex" }],
    }, {
      source: "/:path*",
      headers: securityHeaders({
        api: process.env.NEXT_PUBLIC_API_BASE_URL, isDevelopment: process.env.NODE_ENV === "development",
      }),
    }];
  },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
