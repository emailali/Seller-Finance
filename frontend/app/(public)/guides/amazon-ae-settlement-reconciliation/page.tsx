import Link from "next/link";
import { GuidePage, GuideTable, Source, Sum } from "@/components/public/guide-page";
import { Money } from "@/components/shared/money";
import { guide, guidePath } from "@/lib/guides";
import { negate, sumAmounts } from "@/lib/money";
import { SAMPLE, SAMPLE_FILE } from "@/lib/sample";
import { guideMetadata } from "@/lib/seo";

export const metadata = guideMetadata(guide("amazon-ae-settlement-reconciliation"));

export default function Page() {
  const [unknown] = SAMPLE.unmapped;
  return (
    <GuidePage
      slug="amazon-ae-settlement-reconciliation"
      intro="An Amazon.ae settlement reconciles when three figures agree: the sum of its rows, the total it states, and the deposit in your bank. Here is how to check all three."
    >
      <h2>Get the right file</h2>
      <p>
        You need the settlement report in the “Flat File V2” layout, which has one row for each charge. Amazon makes settlement
        reports on its own schedule. <Source href="https://developer-docs.amazon/sp-api/docs/report-type-values-settlement">They cannot be requested</Source>,
        so look for finished ones in the Payments section of Seller Central. If you want to follow along first, use our{" "}
        <a href={SAMPLE_FILE} download>sample settlement file (CSV)</a>.
      </p>
      <GuideTable
        caption="The columns that matter"
        head={["Column", "What it tells you"]}
        rows={[
          [<code key="1">settlement-id</code>, "Which statement the row belongs to"],
          [<code key="2">deposit-date</code>, "The day of the payout"],
          [<code key="3">total-amount</code>, "The payout that Amazon states"],
          [<code key="4">amount-type</code>, "The group of the charge, such as ItemPrice or ItemFees"],
          [<code key="5">amount-description</code>, "The charge itself, such as Principal or Commission"],
          [<code key="6">amount</code>, "The amount with its sign. A minus is taken from you"],
        ]}
      />

      <h2>Reconcile the settlement in five steps</h2>
      <ol>
        <li>Note the stated total and the deposit date.</li>
        <li>Add up <code>amount</code> over all rows of that settlement. Do not add <code>total-amount</code> to it.</li>
        <li>Compare your sum with the stated total. They have to match exactly.</li>
        <li>
          Group the rows by <code>amount-description</code>, and look at every name you do not know. For each product, divide the
          commission by the price. The rate should not change from one sale to the next.
        </li>
        <li>
          Compare the stated total with the bank.{" "}
          <Source href="https://sell.amazon.com/blog/amazon-seller-payments">Amazon’s own guide</Source>, written mainly for its US
          store, says that a payment can take up to five business days to arrive.
        </li>
      </ol>

      <h2>A worked example</h2>
      <p>The sample file states a payout of <Money value={SAMPLE.stated_total} />. Its rows say something else:</p>
      <Sum
        caption="Example: sample settlement, 1 to 14 December"
        lines={[
          { label: "Rows with a clear meaning", value: <Money value={sumAmounts([SAMPLE.net_payout, SAMPLE.deductions.unmapped])} /> },
          { label: "“Handling correction”, an unknown charge", value: <Money value={unknown.amount} /> },
          { label: "Sum of the rows", value: <Money value={SAMPLE.read_total} />, total: true },
          { label: "Total that the file states", value: <Money value={SAMPLE.stated_total} /> },
          { label: "Not explained by any row", value: <Money value={sumAmounts([SAMPLE.stated_total, negate(SAMPLE.read_total)])} />, total: true },
        ]}
      />
      <p>
        The missing <Money value={SAMPLE.difference} /> has a likely source: a storage fee whose amount reads “see note”. Likely is
        not certain, so the row stays held until Amazon confirms the figure.
      </p>

      <h2>Why the total does not match</h2>
      <GuideTable
        caption="The usual reasons"
        head={["What you see", "What to check"]}
        rows={[
          ["The payout is lower than the sum of the rows", "A reserve. Amazon can hold back part of your balance and carry it into the next period."],
          ["The settlement number ends in .0 or shows an E", "A spreadsheet turned it into a number. Open the original file again with that column set to text."],
          ["Your sum is off by one or two charges", "A filter or a sort left out rows, or an amount was read as text."],
          ["A refund has no sale", "The sale was in an earlier settlement. Match it by order number."],
          ["Bank and settlement differ", "Bank charges, a currency conversion, or two payouts that arrived on one day."],
        ]}
      />
      <p>
        Settlement reports also raise a VAT question: is the price with or without 5%?{" "}
        <Link href={guidePath("uae-vat-marketplace-sellers")}>The VAT guide</Link> shows how to handle a price that does not say.
      </p>
    </GuidePage>
  );
}
