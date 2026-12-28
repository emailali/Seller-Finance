import Link from "next/link";
import { GuidePage, GuideTable, Sum } from "@/components/public/guide-page";
import { Money } from "@/components/shared/money";
import { guide, guidePath } from "@/lib/guides";
import { negate, sumAmounts } from "@/lib/money";
import { SAMPLE } from "@/lib/sample";
import { guideMetadata } from "@/lib/seo";

export const metadata = guideMetadata(guide("seller-ledger"));

export default function Page() {
  const { commission, fulfilment, refunds, unmapped } = SAMPLE.deductions;
  return (
    <GuidePage
      slug="seller-ledger"
      intro="A seller ledger is a running list of everything that moves money on your marketplace accounts: each sale, refund, fee and payout on a line of its own. Kept properly, its lines add up to what arrived in your bank."
    >
      <h2>What goes into a seller ledger</h2>
      <p>
        Your sales figure is not what you were paid. Between the two sit commission, fulfilment, refunds, advertising, storage
        and VAT. A ledger keeps each of them apart, so you can see which one grew. This is one two-week statement as a ledger:
      </p>
      <Sum
        caption="Example: from sales to payout"
        lines={[
          { label: "Products sold", value: <Money value={SAMPLE.gross_sales} /> },
          { label: "VAT collected on sales", value: <Money value={SAMPLE.vat_on_sales} /> },
          { label: "Commission", value: <Money value={negate(commission)} /> },
          { label: "Fulfilment", value: <Money value={negate(fulfilment)} /> },
          { label: "Refunds", value: <Money value={negate(refunds)} /> },
          { label: "Payout you can explain", value: <Money value={sumAmounts([SAMPLE.net_payout, unmapped])} />, total: true },
        ]}
      />
      <p>Each line needs four things to be useful later:</p>
      <ul>
        <li>the date, and the statement it came from</li>
        <li>the order number or product code, if it has one</li>
        <li>the exact name the marketplace gave the charge</li>
        <li>the amount, with its sign, exactly as printed</li>
      </ul>

      <h2>Three ways to keep one</h2>
      <GuideTable
        caption="Spreadsheet, accounting software or reconciliation tool"
        head={["Way", "Good at", "Watch out for"]}
        rows={[
          ["Spreadsheet", "Costs nothing, and you control every cell. Fine for a few statements a month.", "Long order numbers get rounded, filters hide rows, and nobody notices a new kind of fee."],
          ["Accounting software", "Your books, invoices and VAT return in one place.", "Payouts are often booked as one amount, so the fees inside them stay invisible unless someone splits them."],
          ["Reconciliation tool", "Reads marketplace reports line by line and compares them with the bank.", "It does not replace your books or your tax adviser. Ask what it does with rows it does not understand."],
        ]}
      />
      <p>Many sellers use two of them: a reconciliation tool for the marketplace side, and accounting software for the books.</p>

      <h2>What to do with a row you cannot explain</h2>
      <p>
        Sooner or later a report has a charge you have never seen, or an amount that is not a number. There are two bad answers.
        If you leave the row out, your ledger is wrong and looks right. If you put it under “other”, you will never look at it again.
      </p>
      <p>
        The better answer depends on the row. A charge with a clear amount was really taken from you, so count it in the payout,
        but on a line of its own until you know what it is. A row without a clear amount is held: you write it down, note why it
        is unclear, and keep it out of every total. The statement above has one of each, and it still differs from the bank by <Money value={SAMPLE.difference} />. That gap is information. Do not adjust a figure to make it go away.
      </p>

      <h2>A monthly routine</h2>
      <ol>
        <li>Download every statement that was paid in the month.</li>
        <li>Add its lines to the ledger, and check that they add up to the stated payout.</li>
        <li>Compare each payout with the bank, down to the last fils.</li>
        <li>Go through the held rows, and ask the marketplace about the ones you cannot place.</li>
        <li>Compare each product’s commission with last month. A rate that moved is worth a question.</li>
      </ol>
      <p>
        The next two guides do this on real report layouts:{" "}
        <Link href={guidePath("amazon-ae-settlement-reconciliation")}>Amazon.ae settlement reconciliation</Link> and{" "}
        <Link href={guidePath("noon-payout-reconciliation")}>Noon payout reconciliation</Link>.
      </p>
    </GuidePage>
  );
}
