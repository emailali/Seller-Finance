import { absolute } from "@/lib/seo";
import { HOME } from "@/lib/site";

/**
 * The address of the front page, exactly as the sitemap has it. The metadata of Next.js drops the slash after the domain.
 * React puts both tags into the head of the page.
 */
export function FrontPageAddress() {
  return (
    <>
      <link rel="canonical" href={absolute(HOME)} />
      <meta property="og:url" content={absolute(HOME)} />
    </>
  );
}
