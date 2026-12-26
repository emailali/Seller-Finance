/**
 * What a page may load and do. `scripts/page-csp.mjs` adds `script-src` after the build, with the hash of every inline
 * script of each page, so a script that somebody slips into a page does not run.
 *
 * Styles may be inline: React, the charts and the menus write them, and a style cannot send data anywhere because
 * images, fonts and requests are limited too.
 */
export function securityHeaders({ api, isDevelopment }: { api: string | undefined; isDevelopment: boolean }) {
  const policy = [
    "default-src 'none'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "manifest-src 'self'",
    `connect-src ${["'self'", api].filter(Boolean).join(" ")}`,
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];
  return [
    // Development reloads pages with `eval` and a web socket
    { key: "Content-Security-Policy", value: isDevelopment ? policy.slice(-3).join("; ") : policy.join("; ") },
    // For one year, a browser that was here uses https only. Each address says it for itself, so a later subdomain of
    // another kind is not affected. Browsers ignore it over plain http, as on a developer's computer
    { key: "Strict-Transport-Security", value: "max-age=31536000" },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  ];
}
