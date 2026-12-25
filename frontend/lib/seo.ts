import type { Metadata } from "next";
import { GUIDES, guidePath, type Guide } from "./guides";
import { BRAND } from "./navigation";
import { HOME, SITE_URL } from "./site";

/** The pages that search engines may show. Everything else says `noindex`. */
export const PUBLIC_PAGES = [
  { path: HOME, updated: "2026-12-25" },
  { path: "/guides", updated: "2026-12-25" },
  ...GUIDES.map(({ slug, updated }) => ({ path: guidePath(slug), updated })),
];

export const absolute = (path: string) => `${SITE_URL}${path}`;

/** `title` stands as it is, so it needs the name of the product if it should have it. */
export function publicMetadata(path: string, title: string, description: string, type: "website" | "article" = "website"): Metadata {
  // The front page states its own address, see FrontPageAddress.
  const address = path === HOME ? undefined : path;
  return {
    title: { absolute: title },
    description,
    alternates: { canonical: address },
    openGraph: { type, url: address, siteName: BRAND, title, description, locale: "en_AE" },
    twitter: { card: "summary_large_image", title, description },
  };
}

export const guideMetadata = ({ slug, title, description }: Guide) =>
  publicMetadata(guidePath(slug), `${title} | ${BRAND}`, description, "article");

const PUBLISHER = { "@id": absolute("/#organization") };

export const organization = {
  "@type": "Organization", ...PUBLISHER, name: BRAND, url: absolute(HOME), logo: absolute("/logo.png"),
};

/** The name that search engines show above the address. They read it on the front page only. */
export const website = { "@type": "WebSite", "@id": absolute("/#website"), name: BRAND, url: absolute(HOME), publisher: PUBLISHER };

export const breadcrumbs = (trail: { name: string; path: string }[]) => ({
  "@type": "BreadcrumbList",
  itemListElement: trail.map(({ name, path }, index) => ({
    "@type": "ListItem", position: index + 1, name, item: absolute(path),
  })),
});

export const article = ({ slug, heading, description, updated }: Guide) => ({
  "@type": "Article", headline: heading, description, inLanguage: "en", dateModified: updated, datePublished: updated,
  mainEntityOfPage: absolute(guidePath(slug)),
  author: PUBLISHER, publisher: PUBLISHER,
});

/** No price, rating or review: none exists, and search engines treat made-up ones as spam. */
export const application = (description: string) => ({
  "@type": "SoftwareApplication", name: BRAND, url: absolute(HOME), description,
  applicationCategory: "BusinessApplication", operatingSystem: "Web browser", inLanguage: "en", publisher: PUBLISHER,
});
