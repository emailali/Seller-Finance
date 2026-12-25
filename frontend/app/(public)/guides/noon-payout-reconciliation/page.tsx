import Link from "next/link";
import { GuidePage, GuideTable, Source, Sum } from "@/components/public/guide-page";
import { Money } from "@/components/shared/money";
import { guide, guidePath } from "@/lib/guides";
import { sumAmounts } from "@/lib/money";
import { guideMetadata } from "@/lib/seo";

export const metadata = guideMetadata(guide("noon-payout-reconciliation"));

const HELP = "https://helpcenter.noon.partners/en/category/finance-and-payments";
const STATEMENT = [
  { label: "Net proceeds of delivered items", value: "1000.00" },
  { label: "Referral fee", value: "-150.00" },
  { label: "FBN outbound fee", value: "-45.00" },
  { label: "VAT payable, 5% of the two fees", value: "-9.75" },
  { label: "Noon’s share of a promotion", value: "20.00" },
];

export default function Page() {
  return (
    <GuidePage
      slug="noon-payout-reconciliation"
      intro="Noon settles every week, a week behind, and only above a minimum. Once you know that calendar, most “missing” payouts explain themselves. The rest is one sum."
    >
      <h2>When Noon pays UAE sellers</h2>
      <p>
        These rules come from Noon’s <Source href={`${HELP}/payments-processing-policy`}>payments processing policy</Source>. Check it
        for changes before you rely on a date.
      </p>
      <GuideTable
        caption="Example: a statement of Wednesday 2 December 2026"
        head={["Step", "Rule", "In this example"]}
        rows={[
          ["Statement", "Every Wednesday", "2 December"],
          ["Payout", "Thursday of the following week", "10 December"],
          ["In your bank", "1 to 2 business days later, more around holidays", "From 11 December"],
          ["Last day to object", "Within 15 days of the statement", "17 December"],
        ]}
      />

      <h2>Why a weekly payout can be missing</h2>
      <ul>
        <li>
          <strong>You are below the minimum.</strong> Noon pays out from AED 100, or from AED 1,000 if your bank account is in
          another currency. Less than that rolls over until the balance is high enough.
        </li>
        <li><strong>Your fees were higher than your sales.</strong> Then there is nothing to pay for that week.</li>
        <li><strong>The orders are not delivered yet.</strong> A statement covers delivered orders, not placed ones.</li>
      </ul>
      <p>So one bank deposit can belong to several statements. Write down which ones, or the next check will not add up.</p>

      <h2>From net proceeds to the payout</h2>
      <p>
        In Seller Lab, open Payments and Fees, then Statements, choose the dates and download the{" "}
        <Source href={`${HELP}/new-statement-detail-report`}>statement detail report</Source>. For each statement, add up these
        columns and compare the result with <code>total_payment</code>:
      </p>
      <Sum
        caption="Example: one statement"
        lines={[
          ...STATEMENT.map(({ label, value }) => ({ label, value: <Money value={value} /> })),
          { label: "Total payment", value: <Money value={sumAmounts(STATEMENT.map(({ value }) => value))} />, total: true },
        ]}
      />
      <p>
        Noon’s help page says that the fees in this report are without VAT, and that the VAT on them has a line of its own. If you
        leave that line out, your sum is too high by 5% of the fees every week.
      </p>

      <h2>Reconcile the payout with your bank</h2>
      <ol>
        <li>Add up each statement, and check it against its stated total.</li>
        <li>Group the statements that were paid together.</li>
        <li>Find the deposit from the Thursday after, and compare it to the fils.</li>
        <li>Raise any difference with Noon before the 15 days are over.</li>
      </ol>

      <h2>Do not mix two Noon reports</h2>
      <p>
        The <Source href={`${HELP}/statement-of-account`}>Statement of Account</Source> is a summary of a month, with an opening
        and a closing balance. The statement detail report lists each week. Both describe the same money, so use one for the sum
        and the other as a check. Adding them together counts every sale twice.
      </p>
      <p>
        For the invoice behind the fees, see{" "}
        <Link href={guidePath("uae-vat-marketplace-sellers")}>UAE VAT in your marketplace reports</Link>. For the other side of
        your business, see <Link href={guidePath("amazon-ae-settlement-reconciliation")}>Amazon.ae settlement reconciliation</Link>.
      </p>
    </GuidePage>
  );
}
