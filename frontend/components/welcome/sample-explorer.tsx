"use client";

import { Download } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Money } from "@/components/shared/money";
import { negate, sumAmounts, toPlotFils } from "@/lib/money";
import { SAMPLE_FILE, type SampleReport, type SampleRow } from "@/lib/sample";
import { cn } from "@/lib/utils";

type View = "fees" | "held" | "vat";
const VIEWS: { value: View; label: string }[] = [
  { value: "fees", label: "Fee drag" }, { value: "held", label: "Rows to check" }, { value: "vat", label: "VAT range" },
];

const isFee = (row: SampleRow) => row.label === "Commission" || row.label === "FBAPerUnitFulfillmentFee";

export function SampleExplorer({ report, rows }: { report: SampleReport; rows: SampleRow[] }) {
  const [view, setView] = useState<View>("fees");
  const table = useRef<HTMLDivElement>(null);
  // On a phone the table is a window on the file, so it moves to the rows that the text is about
  useEffect(() => {
    const row = table.current?.querySelector<HTMLElement>("tr[data-lit]");
    if (table.current && row) table.current.scrollTop = row.offsetTop - 64;
  }, [view]);
  const held = new Set(report.held.map((row) => row.row_number));
  const isUnknown = (row: SampleRow) => report.unmapped.some(({ label }) => label.endsWith(` / ${row.label}`));
  const withVatRow = new Set(rows.filter((row) => row.label === "Tax").map((row) => row.product));
  const isLit = (row: SampleRow) =>
    view === "held" ? held.has(row.number) || isUnknown(row)
      : view === "fees" ? isFee(row)
        : row.label === "Tax" || (row.label === "Principal" && !withVatRow.has(row.product));

  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-3 border-b p-4">
        {/* Plain radio buttons, so this page needs no library for them */}
        <fieldset className="flex rounded-lg border bg-subtle p-0.5 max-sm:w-full">
          <legend className="sr-only">What to look at</legend>
          {VIEWS.map(({ value, label }) => (
            <label key={value} className="flex h-8 flex-1 cursor-pointer items-center justify-center rounded-md border border-transparent px-2.5 text-xs font-medium whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground has-checked:border-border has-checked:bg-card has-checked:text-foreground has-checked:shadow-xs has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring">
              <input type="radio" name="sample-view" value={value} checked={view === value} onChange={() => setView(value)} className="sr-only" />
              {label}
            </label>
          ))}
        </fieldset>
        <a
          href={SAMPLE_FILE} download
          className="inline-flex items-center gap-1.5 py-1.5 text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground sm:ml-auto"
        >
          <Download className="size-3.5" aria-hidden /> Download the invented file (CSV)
        </a>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div aria-live="polite" className="p-5 lg:order-2 lg:border-l">
          {view === "fees" ? <FeesView report={report} /> : view === "held" ? <HeldView report={report} /> : <VatView report={report} />}
        </div>
        <div ref={table} className="relative max-h-[320px] overflow-y-auto border-t lg:order-1 lg:max-h-none lg:border-t-0" tabIndex={0} role="region" aria-label="Rows of the invented file">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-card text-muted-foreground shadow-[inset_0_-1px_0_var(--border)]">
              <tr>
                <th scope="col" className="num w-10 py-2 pr-2 pl-3 text-right font-normal">Row</th>
                <th scope="col" className="px-2 py-2 font-normal">What the file says</th>
                <th scope="col" className="px-2 py-2 font-normal max-sm:hidden">Product</th>
                <th scope="col" className="py-2 pr-3 pl-2 text-right font-normal">Amount</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const lit = isLit(row);
                return (
                  <tr
                    key={row.number} data-lit={lit || undefined}
                    className={cn(
                      "border-t border-border/60 transition-colors",
                      lit ? "bg-primary-tint text-foreground" : "text-muted-foreground",
                      lit && view === "held" && "bg-status-estimated/12",
                    )}
                  >
                    <td className={cn("num border-l-2 border-transparent py-1.5 pr-2 pl-3 text-right", lit && (view === "held" ? "border-status-estimated" : "border-primary"))}>
                      {row.number}
                    </td>
                    <td className="px-2 py-1.5 wrap-anywhere">
                      <span className="sr-only">{lit ? "Selected: " : ""}</span>{row.kind}, {row.label}
                    </td>
                    <td className="num px-2 py-1.5 max-sm:hidden">{row.product || "-"}</td>
                    <td className="num py-1.5 pr-3 pl-2 text-right whitespace-nowrap">{row.amount.replace("-", "\u2212")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function Finding({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <>
      <h3 className="text-lg leading-snug font-semibold tracking-tight text-balance">{title}</h3>
      <div className="mt-3 space-y-3 text-sm leading-relaxed text-muted-foreground">{children}</div>
    </>
  );
}

function FeesView({ report }: { report: SampleReport }) {
  const { commission, fulfilment, refunds } = report.deductions;
  const whole = toPlotFils(report.gross_sales);
  const parts = [
    { label: "Commission", value: commission, color: "bg-(--chart-costs)" },
    { label: "Fulfilment", value: fulfilment, color: "bg-(--chart-sales)" },
    { label: "Refunds", value: refunds, color: "bg-status-incomplete" },
  ];
  return (
    <Finding title={`${report.fee_drag_percent}% of sales went to fees before a single refund`}>
      <dl className="space-y-3">
        {parts.map(({ label, value, color }) => (
          <div key={label} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1">
            <dt>{label}</dt>
            <dd><Money value={value} className="text-foreground" /></dd>
            <dd aria-hidden className="col-span-2 h-1.5 rounded-full bg-subtle">
              <div className={cn("h-full rounded-full", color)} style={{ width: `${(toPlotFils(value) / whole) * 100}%` }} />
            </dd>
          </div>
        ))}
      </dl>
      <p>
        Fees took <Money value={sumAmounts([commission, fulfilment])} className="text-foreground" /> of{" "}
        <Money value={report.gross_sales} className="text-foreground" /> sold. The bars show each part of those sales.
        Refunds are kept apart, so a bad return week does not hide inside your fee rate.
      </p>
    </Finding>
  );
}

function HeldView({ report }: { report: SampleReport }) {
  const [unknown] = report.unmapped;
  const [unreadable] = report.held;
  return (
    <Finding title="Two rows make no sense. Neither one is hidden or guessed.">
      <ul className="space-y-3">
        <li>
          <span className="font-medium text-foreground">Unknown charge:</span> a “Handling correction” of{" "}
          <Money value={unknown.amount} className="text-foreground" />. It was taken from the payout, so it counts there, on a line of its own. It is in no fee figure until you say what it is.
        </li>
        <li>
          <span className="font-medium text-foreground">Row {unreadable.row_number}:</span> a storage fee whose amount reads “see note”. That is not a number, so none is made up and the row is held for you.
        </li>
      </ul>
      <p>
        With the unknown charge counted, the statement is still <Money value={report.difference} className="text-foreground" />{" "}
        short. The app keeps that gap on screen instead of adjusting a figure to make it go away.
      </p>
    </Finding>
  );
}

function VatView({ report }: { report: SampleReport }) {
  const [low, high] = report.vat_on_sales_range;
  const [least, most] = report.contribution_range;
  return (
    <Finding title="The lamp has no VAT row, so you get a range and not a guess">
      <p>
        The file states <Money value={low} className="text-foreground" /> of VAT on sales. If the lamp’s price already includes 5%,
        another <Money value={sumAmounts([high, negate(low)])} className="text-foreground" /> of it is VAT.
      </p>
      <dl className="divide-y rounded-lg border">
        {[["VAT on sales", low, high], ["Left after marketplace costs", least, most]].map(([label, from, to]) => (
          <div key={label} className="flex flex-wrap items-baseline justify-between gap-x-3 px-3 py-2">
            <dt>{label}</dt>
            <dd className="text-foreground"><Money value={from} /> to <Money value={to} currency={false} /></dd>
          </div>
        ))}
      </dl>
      <p>
        {report.lines_without_vat_facts} rows, most of them fees, do not say how much VAT they hold. The range closes as your
        tax invoices and reports fill them in. It is not a VAT return.
      </p>
    </Finding>
  );
}
