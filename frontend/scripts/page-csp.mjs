/**
 * Runs after `next build` and gives each page its own `script-src`: files of this site, and the inline scripts that the
 * build wrote into the page, by their hash. A nonce would need every page to be rendered again for every visitor.
 *
 * It works only while every page is written once, at build time. So it stops the build if one is not.
 */
import { createHash } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const KEY = "Content-Security-Policy";
const INLINE = /<script(?<attributes>[^>]*)>(?<text>[\s\S]*?)<\/script>/g;

/** The hashes of what the browser would run. JSON for search engines is data, and never runs. */
export function hashesOf(html) {
  const found = new Set();
  for (const { groups: { attributes, text } } of html.matchAll(INLINE)) {
    if (/\ssrc=/.test(attributes) || /type="application\/(ld\+)?json"/.test(attributes)) continue;
    found.add(`'sha256-${createHash("sha256").update(text).digest("base64")}'`);
  }
  return [...found].sort();
}

/** Header rules to put after the existing ones, because the last rule for a header wins. */
export function rulesFor({ pages, rewrites, base }) {
  const rule = (source, hashes, has) => ({
    source, ...(has && { has }),
    headers: [{ key: KEY, value: `${base}; script-src ${["'self'", ...hashes].join(" ")}` }],
  });
  const hashes = new Map(pages.map(({ path, html }) => [path, hashesOf(html)]));
  const errors = ["/_not-found", "/_global-error"].flatMap((path) => hashes.get(path) ?? []);
  const shown = [...hashes].filter(([path]) => !path.startsWith("/_"));
  return [
    // Any address can turn out to be a page that does not exist
    rule("/:path*", [...new Set(errors)]),
    ...shown.map(([path, own]) => rule(path, own)),
    ...rewrites.map(({ source, destination, has }) => {
      if (!hashes.has(destination)) throw new Error(`${destination} is not a page`);
      return rule(source, hashes.get(destination), has);
    }),
  ];
}

function main(folder) {
  const read = (name) => JSON.parse(readFileSync(`${folder}/${name}`, "utf8"));
  const { routes, dynamicRoutes } = read("prerender-manifest.json");
  const manifest = read("routes-manifest.json");
  const written = Object.entries(routes).filter(([, { dataRoute }]) => dataRoute);
  const pages = written.map(([path, { initialRevalidateSeconds }]) => {
    const file = `${folder}/server/app${path === "/" ? "/index" : path}`;
    const { postponed } = existsSync(`${file}.meta`) ? JSON.parse(readFileSync(`${file}.meta`, "utf8")) : {};
    if (initialRevalidateSeconds !== false || postponed)
      throw new Error(`${path} is not written once at build time, so its scripts cannot be known. See scripts/page-csp.mjs.`);
    return { path, html: readFileSync(`${file}.html`, "utf8") };
  });
  const all = Object.values(read("app-path-routes-manifest.json"));
  const unknown = manifest.staticRoutes.map(({ page }) => page).filter((page) => all.includes(page) && !(page in routes));
  if (Object.keys(dynamicRoutes).length || manifest.dynamicRoutes.length || unknown.length)
    throw new Error(`These pages are not written at build time: ${[...Object.keys(dynamicRoutes), ...unknown].join(", ")}`);

  const base = manifest.headers.flatMap(({ headers }) => headers).findLast(({ key }) => key === KEY)?.value;
  if (!base?.includes("default-src 'none'")) throw new Error("The policy of next.config.ts is missing.");
  if (base.includes("script-src")) throw new Error("This build already has its script-src. Build again first.");
  const rules = rulesFor({ pages, rewrites: manifest.rewrites.beforeFiles, base });
  manifest.headers.push(...rules);
  writeFileSync(`${folder}/routes-manifest.json`, JSON.stringify(manifest));
  console.log(`Content-Security-Policy: scripts of ${pages.length} pages, in ${rules.length} rules`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main(fileURLToPath(new URL("../.next", import.meta.url)));
