import type { NextConfig } from "next";
import { HEADERS, REDIRECTS, REWRITES } from "./lib/site";

const nextConfig: NextConfig = {
  poweredByHeader: false,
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
      headers: [
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      ],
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
