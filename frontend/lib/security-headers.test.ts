import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "vitest";
import { hashesOf, rulesFor } from "../scripts/page-csp.mjs";
import { securityHeaders } from "./security-headers";

const API = "https://api.example.com";
const headers = Object.fromEntries(securityHeaders({ api: API, isDevelopment: false }).map(({ key, value }) => [key, value]));
const sha = (text: string) => `'sha256-${createHash("sha256").update(text).digest("base64")}'`;

test("a page may talk to its own server and the API, and nothing else is allowed unless it is named", () => {
  const policy = headers["Content-Security-Policy"].split("; ");
  assert.ok(policy.includes("default-src 'none'"));
  assert.ok(policy.includes(`connect-src 'self' ${API}`));
  assert.ok(policy.includes("frame-ancestors 'none'") && policy.includes("base-uri 'none'"));
  assert.ok(!/unsafe-eval|\*|https:(?!\/\/api\.example\.com)/.test(policy.join()));
  assert.match(headers["Strict-Transport-Security"], /^max-age=31536000$/);
});

test("development keeps only what does not stop its reloading", () => {
  const [{ value }] = securityHeaders({ api: undefined, isDevelopment: true });
  assert.equal(value, "base-uri 'none'; form-action 'self'; frame-ancestors 'none'");
});

const PAGE = `<script src="/_next/a.js" async=""></script><script>one()</script><script type="application/ld+json">{"a":1}</script>
<script id="_R_">two();
three()</script><script>one()</script>`;

test("each inline script counts once, by exactly its text. Files and data do not count", () => {
  assert.deepEqual(hashesOf(PAGE), [sha("one()"), sha("two();\nthree()")].sort());
});

test("each page allows its own scripts only, also behind another address", () => {
  const site = [{ type: "host", value: "example\\.com" }];
  const rules = rulesFor({
    base: "default-src 'none'",
    rewrites: [{ source: "/", destination: "/welcome", has: site }],
    pages: [
      { path: "/", html: "<script>app()</script>" }, { path: "/welcome", html: "<script>site()</script>" },
      { path: "/_not-found", html: "<script>lost()</script>" }, { path: "/_global-error", html: "<script>broken()</script>" },
    ],
  });
  assert.deepEqual(rules.map(({ source, has, headers: [{ value }] }) => [source, has, value.replace("default-src 'none'; script-src 'self' ", "")]), [
    ["/:path*", undefined, `${sha("lost()")} ${sha("broken()")}`],
    ["/", undefined, sha("app()")],
    ["/welcome", undefined, sha("site()")],
    ["/", site, sha("site()")],
  ]);
  assert.throws(() => rulesFor({ base: "", pages: [], rewrites: [{ source: "/", destination: "/gone" }] }), /not a page/);
});
