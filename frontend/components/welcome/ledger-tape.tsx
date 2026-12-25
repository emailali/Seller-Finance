import { Money } from "@/components/shared/money";
import { negate, sumAmounts } from "@/lib/money";
import type { SampleReport } from "@/lib/sample";
import { cn } from "@/lib/utils";

/** From what was sold to what was paid, one line at a time. Every figure comes from the sample file. */
export function LedgerTape({ report }: { report: SampleReport }) {
  const { deductions, held } = report;
  const heldAmount = held.find((row) => row.amount)?.amount ?? "0.00";
  const rows: { label: string; value: string; kind?: "total" | "open" }[] = [
    { label: "Products sold", value: report.gross_sales },
    { label: "VAT collected", value: report.vat_on_sales },
    { label: "Commission", value: negate(deductions.commission) },
    { label: "Fulfilment", value: negate(deductions.fulfilment) },
    { label: "Refunds", value: negate(deductions.refunds) },
    { label: "What the app can explain", value: report.net_payout, kind: "total" },
    { label: "Unknown charge, held for you to check", value: heldAmount, kind: "open" },
    { label: "Still missing, and shown as missing", value: sumAmounts([report.stated_total, negate(report.read_total)]), kind: "open" },
    { label: "Paid to the bank", value: report.stated_total, kind: "total" },
  ];
  return (
    <figure className="rounded-xl border bg-card shadow-2xl shadow-black/20">
      <figcaption className="flex items-baseline justify-between gap-3 border-b px-5 py-3.5 text-xs text-muted-foreground">
        <span>One statement, two weeks</span>
        <span className="rounded-md border border-dashed px-1.5 py-0.5 font-medium">Invented data</span>
      </figcaption>
      <dl className="px-5 py-2">
        {rows.map(({ label, value, kind }) => (
          <div
            key={label}
            className={cn(
              "flex items-baseline justify-between gap-4 py-2 text-sm",
              kind === "total" ? "border-t font-semibold" : "text-muted-foreground",
              kind === "open" && "-mx-2 my-1 rounded-md border border-dashed border-status-estimated/60 bg-status-estimated/8 px-2 text-status-estimated-ink",
            )}
          >
            <dt>{label}</dt>
            <dd><Money value={value} currency={kind === "total"} className={kind === "open" ? undefined : "text-foreground"} /></dd>
          </div>
        ))}
      </dl>
    </figure>
  );
}
