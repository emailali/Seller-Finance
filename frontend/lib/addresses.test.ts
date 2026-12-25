import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { getRedirectUrl, getRewrittenUrl, unstable_getResponseFromNextConfig as respond } from "next/experimental/testing/server";
import { describe, expect, test } from "vitest";
import nextConfig from "@/next.config";
import { addresses } from "./addresses";
import { PUBLIC_PAGES } from "./seo";

const SITE = "https://ledgerpulse.org";
const APP = "https://app.ledgerpulse.org";
/** The address that the host gives the server besides ours. */
const HOST = "https://seller-finance-web.onrender.com";
const ask = (url: string) => respond({ url, nextConfig, headers: { host: new URL(url).host } });
const appPages = readdirSync("app/(app)", { withFileTypes: true }).filter((one) => one.isDirectory()).map(({ name }) => `/${name}`);

/** Follows redirects as a browser does, and says where they end. */
async function visit(url: string, hops = 0): Promise<{ url: string; hops: number }> {
  const response = await ask(url);
  const next = getRedirectUrl(response);
  if (!next) return { url, hops };
  assert.equal(response.status, 301);
  assert.ok(hops < 3, `${url} goes round in circles`);
  return visit(next, hops + 1);
}

describe("each page has one address", () => {
  test.each([
    [`${APP}/welcome`, `${SITE}/`],
    [`${SITE}/welcome`, `${SITE}/`],
    ["https://www.ledgerpulse.org/", `${SITE}/`],
    ["https://www.ledgerpulse.org/welcome", `${SITE}/`],
    ["https://www.ledgerpulse.org/guides/seller-ledger", `${SITE}/guides/seller-ledger`],
    [`${APP}/guides`, `${SITE}/guides`],
    [`${APP}/guides/noon-payout-reconciliation?from=mail`, `${SITE}/guides/noon-payout-reconciliation?from=mail`],
    [`${APP}/guides/`, `${SITE}/guides`],
    [`${APP}/guides/seller-ledger/`, `${SITE}/guides/seller-ledger`],
    [`${APP}/sitemap.xml`, `${SITE}/sitemap.xml`],
    [`${HOST}/welcome`, `${SITE}/`],
    [`${HOST}/guides/seller-ledger`, `${SITE}/guides/seller-ledger`],
    [`${SITE}/guides/`, `${SITE}/guides`],
    [`${APP}/analytics/`, `${APP}/analytics`],
    ...appPages.map((page) => [`${SITE}${page}`, `${APP}${page}`]),
  ])("%s moves to %s in one step", async (from, to) => {
    assert.deepEqual(await visit(from), { url: to, hops: 1 });
  });

  test("a page at its own address stays there", async () => {
    const own = [...PUBLIC_PAGES.map(({ path }) => SITE + path), `${APP}/`, ...appPages.map((page) => APP + page)];
    for (const url of [...own, `${APP}/robots.txt`, `${SITE}/robots.txt`, `${SITE}/sample-amazon-settlement.csv`])
      assert.deepEqual(await visit(url), { url, hops: 0 });
  });

  test("only the bare domain shows the public page at /", async () => {
    assert.equal(new URL(getRewrittenUrl(await ask(`${SITE}/`))!).pathname, "/welcome");
    for (const host of [APP, "https://app-ledgerpulse.org", "https://ledgerpulse.org.evil.example", HOST])
      assert.equal(getRewrittenUrl(await ask(`${host}/`)), null, host);
  });
});

test("only the public pages may be in a search engine, and only at their own address", async () => {
  const says = async (url: string) => (await ask(url)).headers.get("x-robots-tag");
  for (const { path } of PUBLIC_PAGES) assert.equal(await says(SITE + path), null, path);
  for (const path of ["/robots.txt", "/sitemap.xml", "/logo.png"]) assert.equal(await says(SITE + path), null, path);
  for (const host of [APP, HOST]) {
    for (const path of ["/", ...appPages]) assert.equal(await says(host + path), "noindex, nofollow", host + path);
    // A search engine that follows a move must not read "noindex" on the way.
    for (const path of ["/welcome", "/guides", "/guides/seller-ledger", "/sitemap.xml", "/robots.txt"])
      assert.equal(await says(host + path), null, host + path);
  }
});

// The test server above drops a slash at the end, and the real one does not. "Check staging" tests the real one.
test("a slash at the end costs no second step", () => {
  const moves = addresses(SITE, APP).redirects.filter(({ destination }) => destination.startsWith("https:"));
  const sources = moves.map(({ source }) => source);
  assert.ok(sources.filter((source) => !source.endsWith("/")).every((source) => sources.includes(`${source}/`)), sources.join(" "));
});

test("with one address for both, nothing moves", () => {
  expect(addresses("http://localhost:3000", "http://localhost:3000")).toEqual({ home: "/welcome", signIn: "/", redirects: [], rewrites: [], headers: [] });
});
