import Link from "next/link";
import { GuidePage, GuideTable, Source, Sum } from "@/components/public/guide-page";
import { Money } from "@/components/shared/money";
import { guide, guidePath } from "@/lib/guides";
import { negate, sumAmounts } from "@/lib/money";
import { SAMPLE } from "@/lib/sample";
import { guideMetadata } from "@/lib/seo";

export const metadata = guideMetadata(guide("uae-vat-marketplace-sellers"));

export default function Page() {
  const [low, high] = SAMPLE.vat_on_sales_range;
  return (
    <GuidePage
      slug="uae-vat-marketplace-sellers"
      intro="Marketplace reports tell you some of your VAT, not all of it. Sort every amount into one of three tiers, and you know how far you can trust the total before your tax adviser asks."
    >
      <h2>The basics</h2>
      <p>
        The standard rate in the UAE has been 5% since 1 January 2018. According to the{" "}
        <Source href="https://mof.gov.ae/en/public-finance/tax/vat/">Ministry of Finance</Source>, a business must register once its
        taxable supplies and imports exceed AED 375,000, and may register from AED 187,500. This guide is about reading your
        reports. It is not tax advice.
      </p>

      <h2>Three tiers of certainty</h2>
      <GuideTable
        caption="Reported, checked or a range"
        head={["Tier", "What it means", "Where it comes from"]}
        rows={[
          ["Reported", "The marketplace states the VAT as an amount", "A VAT row or column in a settlement, statement or order report"],
          ["Checked", "The amount agrees with a tax invoice", "The invoice for the fees of the same period"],
          ["Range", "Nothing states it, so you know only the lowest and the highest it can be", "A price or fee that does not say whether VAT is in it"],
        ]}
      />
      <p>Only the second tier is ready for your books. The first still needs its invoice, and the third needs an answer.</p>

      <h2>How to take 5% VAT out of a price</h2>
      <p>
        If a price includes VAT, do not take 5% of it. Divide it by 1.05 to get the price without VAT. What is left over is the VAT.
      </p>
      <Sum
        caption="Example: a price that includes VAT"
        lines={[
          { label: "Price with VAT", value: <Money value="189.00" /> },
          { label: "Price without VAT, 189.00 ÷ 1.05", value: <Money value="180.00" /> },
          { label: "VAT", value: <Money value="9.00" />, total: true },
        ]}
      />

      <h2>When a report does not say</h2>
      <p>
        Take a lamp that sold for 180.00, in a report with no VAT row for it. Either the price is without VAT and the VAT is stated
        nowhere, or it is included and comes to 180.00 − 180.00 ÷ 1.05 = {sumAmounts([high, negate(low)])}. Until you know, the VAT
        that your report shows for this sale is between those two. In our sample statement, that alone moves the VAT on sales:
      </p>
      <Sum
        caption="Example: VAT on the sales of one statement"
        lines={[
          { label: "Lowest, stated in the report", value: <Money value={low} /> },
          { label: "Highest, if the lamp’s price includes VAT", value: <Money value={high} /> },
        ]}
      />
      <p>
        A midpoint would look tidier, and it would be wrong in both cases. Keep the range, and close it with a fact: a tax
        invoice, or the marketplace’s own answer.
      </p>

      <h2>VAT on marketplace fees</h2>
      <ul>
        <li>
          <strong>Noon:</strong> the fees in the <Source href="https://helpcenter.noon.partners/en/category/finance-and-payments/new-statement-detail-report">statement detail report</Source>{" "}
          are without VAT, which has a line of its own. The{" "}
          <Source href="https://helpcenter.noon.partners/en/category/finance-and-payments/understanding-the-noon-fees-invoices">tax invoice for the fees</Source>{" "}
          is in Seller Lab under Invoices and Credit Notes.
        </li>
        <li>
          <strong>Amazon.ae:</strong> do not assume either way. Compare the fees of a settlement with the tax invoice for the same
          period, and note whether they agree with or without 5%.
        </li>
      </ul>
      <p>
        To get the totals to compare, start with{" "}
        <Link href={guidePath("amazon-ae-settlement-reconciliation")}>an Amazon.ae settlement</Link> or{" "}
        <Link href={guidePath("noon-payout-reconciliation")}>a Noon statement</Link>.
      </p>
    </GuidePage>
  );
}
