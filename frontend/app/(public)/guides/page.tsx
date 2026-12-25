import { GuideList } from "@/components/public/guide-page";
import { JsonLd } from "@/components/public/json-ld";
import { BRAND } from "@/lib/navigation";
import { breadcrumbs, organization, publicMetadata } from "@/lib/seo";
import { HOME } from "@/lib/site";

const HEADING = "Guides for Amazon.ae and Noon sellers";
const DESCRIPTION =
  "Plain guides for UAE marketplace sellers: what a seller ledger is, how to reconcile Amazon.ae settlements and Noon payouts, and how to read UAE VAT in the reports.";

export const metadata = publicMetadata("/guides", `${HEADING} | ${BRAND}`, DESCRIPTION);

export default function Page() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-10 md:px-6 md:py-14">
      <JsonLd graph={[organization, breadcrumbs([{ name: "Home", path: HOME }, { name: "Guides", path: "/guides" }])]} />
      <h1 className="text-[clamp(1.8rem,4.6vw,2.6rem)] leading-[1.12] font-semibold tracking-tight text-balance">{HEADING}</h1>
      <p className="mt-4 max-w-2xl text-lg leading-relaxed text-muted-foreground">
        How to get from what you sold to what your bank received, with sums you can check yourself. You need no account to use them.
      </p>
      <GuideList className="mt-8" />
    </div>
  );
}
