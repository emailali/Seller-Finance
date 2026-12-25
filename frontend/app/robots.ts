import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

/** Pages behind the sign-in say `noindex` themselves. A crawler has to be let in to read that. */
export default function robots(): MetadataRoute.Robots {
  return { rules: { userAgent: "*", allow: "/" }, sitemap: `${SITE_URL}/sitemap.xml` };
}
