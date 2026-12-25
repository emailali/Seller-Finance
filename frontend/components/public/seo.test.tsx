// @vitest-environment jsdom
import assert from "node:assert/strict";
import { existsSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { cleanup, render } from "@testing-library/react";
import type { Metadata } from "next";
import { afterEach, describe, test, vi } from "vitest";
import { metadata as privatePages } from "@/app/(app)/layout";
import Layout from "@/app/(public)/layout";
import robots from "@/app/robots";
import sitemap from "@/app/sitemap";
import { GUIDES, guidePath } from "@/lib/guides";
import { sumAmounts } from "@/lib/money";
import { BRAND } from "@/lib/navigation";
import { PUBLIC_PAGES } from "@/lib/seo";
import { HOME, SIGN_IN, SITE_URL } from "@/lib/site";

vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
afterEach(cleanup);

type Page = { default: () => React.ReactNode; metadata: Metadata };
const files = import.meta.glob<Page>("../../app/*public*/**/page.tsx", { eager: true });
const pages = new Map(Object.entries(files).map(([file, page]) => {
  const folder = file.replace(/^.*\(public\)|\/page\.tsx$/g, "");
  return [folder === "/welcome" ? HOME : folder, page];
}));
const titleOf = ({ metadata }: Page) => (metadata.title as { absolute: string }).absolute;

test("every public page is in the sitemap, and nothing else is", () => {
  assert.deepEqual([...pages.keys()].sort(), PUBLIC_PAGES.map(({ path }) => path).sort());
  assert.deepEqual(sitemap().map(({ url }) => url), PUBLIC_PAGES.map(({ path }) => SITE_URL + path));
  assert.equal(sitemap()[0].url, "https://ledgerpulse.org/");
});

test("pages behind the sign-in stay out of search engines, which may read that they do", () => {
  assert.deepEqual(privatePages.robots, { index: false, follow: false });
  assert.deepEqual(robots(), { rules: { userAgent: "*", allow: "/" }, sitemap: `${SITE_URL}/sitemap.xml` });
});

test("no two pages share a title or a description", () => {
  const all = [...pages.values()];
  assert.equal(new Set(all.map(titleOf)).size, all.length);
  assert.equal(new Set(all.map(({ metadata }) => metadata.description)).size, all.length);
});

describe.each([...pages.keys()])("%s", (path) => {
  const page = pages.get(path)!;
  const show = () => render(<Layout><page.default /></Layout>).container;

  test("tells search engines and messengers what it is", () => {
    const { metadata } = page;
    show();
    const stated = {
      canonical: document.head.querySelector<HTMLLinkElement>("link[rel=canonical]")?.getAttribute("href"),
      og: document.head.querySelector("meta[property='og:url']")?.getAttribute("content"),
    };
    // Next.js would drop the slash after the domain, and the sitemap has it.
    if (path === HOME) assert.deepEqual(stated, { canonical: sitemap()[0].url, og: sitemap()[0].url });
    else assert.deepEqual(stated, { canonical: undefined, og: undefined });
    assert.equal(metadata.alternates?.canonical, path === HOME ? undefined : path);
    assert.ok(titleOf(page).includes(BRAND));
    assert.ok(titleOf(page).length <= 65, `${titleOf(page).length} characters`);
    assert.ok(metadata.description!.length >= 70 && metadata.description!.length <= 165, `${metadata.description!.length} characters`);
    assert.equal(metadata.openGraph?.url, path === HOME ? undefined : path);
    assert.equal(metadata.openGraph?.title, titleOf(page));
    assert.equal(metadata.robots, undefined);
    assert.ok(existsSync(join("app/(public)", path === HOME ? "welcome" : path, "opengraph-image.tsx")));
  });

  test("has one main heading, and no level is skipped", () => {
    const levels = [...show().querySelectorAll("h1, h2, h3, h4")].map((one) => Number(one.tagName[1]));
    assert.equal(levels.filter((level) => level === 1).length, 1);
    assert.equal(levels[0], 1);
    levels.reduce((before, level) => { assert.ok(level <= before + 1, levels.join(" ")); return level; });
  });

  test("links only to pages and places that exist", () => {
    const links = [...show().querySelectorAll<HTMLAnchorElement>("a[href]")];
    assert.ok(links.filter((one) => one.textContent === "Sign in").every((one) => one.getAttribute("href") === SIGN_IN));
    for (const anchor of links.filter((one) => /^[/#]/.test(one.getAttribute("href")!))) {
      const [target, place] = anchor.getAttribute("href")!.split("#");
      if (target && !target.endsWith(".csv")) assert.ok(pages.has(target), target);
      if (!place) continue;
      const Target = pages.get(target || path)!.default;
      assert.ok(render(<Layout><Target /></Layout>).container.querySelector(`#${place}`), `${target}#${place}`);
    }
  });

  test("its structured data says only what the page says", () => {
    const container = show();
    const graph: Record<string, unknown>[] = JSON.parse(container.querySelector("script")!.textContent!)["@graph"];
    container.querySelector("script")!.remove();
    const text = container.textContent!;
    for (const one of graph) {
      if (one["@type"] === "Article") assert.ok(text.includes(one.headline as string));
      if (one["@type"] === "BreadcrumbList" && path !== "/guides")
        for (const { name } of one.itemListElement as { name: string }[]) assert.ok(text.includes(name), name);
    }
    // "Seller Ledger" is another company's product. A seller ledger is a thing, and a guide explains it.
    assert.doesNotMatch(text + JSON.stringify(graph) + titleOf(page), /Seller Ledger/);
    assert.doesNotMatch(titleOf(page), /FeeDiff/, "it names one check, not the product");
    assert.doesNotMatch(JSON.stringify(graph), /"(offers|price|review|aggregateRating)":|@gmail/i, "none exists, so none is claimed");
  });
});

test("the sums in the guides add up", () => {
  for (const { slug } of GUIDES) {
    const { default: Guide } = pages.get(guidePath(slug))!;
    const { container } = render(<Guide />);
    for (const figure of container.querySelectorAll("figure")) {
      const caption = figure.querySelector("figcaption")!.textContent!;
      const values = [...figure.querySelectorAll("data")].map((one) => one.value);
      if (/^Example: (from sales to payout|one statement)$/.test(caption))
        assert.equal(sumAmounts(values.slice(0, -1)), values.at(-1), caption);
      if (caption.startsWith("Example: sample settlement")) {
        assert.equal(sumAmounts(values.slice(0, 2)), values[2]);
        assert.equal(sumAmounts([values[2], values[4]]), values[3]);
      }
      if (caption === "Example: a price that includes VAT") assert.equal(sumAmounts(values.slice(1)), values[0]);
    }
  }
});

test("every folder of the public site has a page", () => {
  const folders = (dir: string): string[] =>
    readdirSync(dir).map((name) => join(dir, name)).filter((name) => statSync(name).isDirectory()).flatMap((name) => [name, ...folders(name)]);
  for (const folder of folders("app/(public)")) assert.ok(existsSync(join(folder, "page.tsx")), folder);
});
