import type { MetadataRoute } from "next";
import { absolute, PUBLIC_PAGES } from "@/lib/seo";

export default function sitemap(): MetadataRoute.Sitemap {
  return PUBLIC_PAGES.map(({ path, updated }) => ({ url: absolute(path), lastModified: updated }));
}
