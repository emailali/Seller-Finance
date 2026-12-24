import { X } from "lucide-react";
import Link from "next/link";
import { useId } from "react";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import {
  BALANCE, DEDUCTION_LABEL, formatCount, NOT_COUNTED_LABEL, overallBalance, rowsText, statementKey, statementName,
} from "@/lib/analytics";
import { formatDate } from "@/lib/period";
import { MARKETPLACE_LABEL, type Analytics, type AnalyticsStatement, type DeductionKey } from "@/lib/types";
import { REPORT } from "@/lib/uploads";
import { cn } from "@/lib/utils";

interface StatementsTableProps {
  data: Analytics;
  deduction: DeductionKey | null;
  picked: string | null;
  onClear: () => void;
}

export function StatementsTable({ data, deduction, picked, onClear }: StatementsTableProps) {
  const id = useId();
  const chosen = data.statements.filter((row) => statementKey(row) === picked);
  const rows = chosen.length > 0 ? chosen : data.statements;
  const head = "px-3 py-2 font-medium whitespace-nowrap";
  return (
    <Card aria-labelledby={`${id}-title`} className="min-w-0 p-0">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 pt-5 pb-3">
        <div>
          <h2 id={`${id}-title`} className="font-semibold">Statements and Reconciliation</h2>
          <p className="text-xs text-muted-foreground">AED. Held rows are in none of the payouts.</p>
        </div>
        {(chosen.length > 0 || deduction) && (
          <Button variant="outline" size="sm" onClick={onClear}>
            <X aria-hidden />
            {chosen.length > 0 ? "Show every statement" : `Hide ${DEDUCTION_LABEL[deduction!].toLowerCase()}`}
          </Button>
        )}
      </div>
      <div className="max-h-[30rem] overflow-auto border-t" tabIndex={0} role="region" aria-label="Table of statements">
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-10 bg-subtle text-xs">
            <tr>
              <th scope="col" className={cn(head, "pl-5 text-left")}>Statement</th>
              <th scope="col" className={cn(head, "text-left")}>Ended</th>
              <th scope="col" className={cn(head, "text-right")}>Gross sales</th>
              {deduction && <th scope="col" className={cn(head, "text-right")}>{DEDUCTION_LABEL[deduction]}</th>}
              <th scope="col" className={cn(head, "text-right")}>Net payout</th>
              <th scope="col" className={cn(head, "text-right")}>Report states</th>
              <th scope="col" className={cn(head, "text-right")}>Bank</th>
              <th scope="col" className={cn(head, "text-left")}>Rows</th>
              <th scope="col" className={cn(head, "text-left")}>Check</th>
              <th scope="col" className={cn(head, "pr-5")}><span className="sr-only">Details</span></th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {rows.map((row) => <Row key={statementKey(row)} row={row} deduction={deduction} />)}
          </tbody>
        </table>
      </div>
      {data.statements_total > data.statements.length && (
        <p className="border-t px-5 py-3 text-xs text-muted-foreground">
          The newest <span className="num">{formatCount(data.statements.length)}</span> of{" "}
          <span className="num">{formatCount(data.statements_total)}</span>. The figures above count them all.
        </p>
      )}
    </Card>
  );
}

function Row({ row, deduction }: { row: AnalyticsStatement; deduction: DeductionKey | null }) {
  const name = statementName(row);
  const result = overallBalance(row);
  const isMoney = row.id !== null;
  const amount = (value: string) =>
    isMoney ? <Money value={value} currency={false} /> : <span className="text-xs font-normal whitespace-nowrap text-muted-foreground">Not counted</span>;
  const stated = (value: string | null, none: string) =>
    value !== null
      ? <Money value={value} currency={false} />
      : row.is_counted && <span className="text-xs whitespace-nowrap text-muted-foreground">{none}</span>;
  return (
    <tr className={cn("align-top hover:bg-subtle", !row.is_counted && "text-muted-foreground")}>
      <th scope="row" className="min-w-48 px-3 py-2.5 pl-5 text-left font-normal">
        <span className="num block font-medium break-all text-foreground">{name}</span>
        <span className="block text-xs text-muted-foreground">
          {MARKETPLACE_LABEL[row.marketplace]}: {row.account}. {REPORT[row.report_type].title}
        </span>
        {row.not_counted && <span className="block text-xs text-muted-foreground">{NOT_COUNTED_LABEL[row.not_counted]}</span>}
      </th>
      <td className="num px-3 py-2.5 whitespace-nowrap">{formatDate(row.ended_on)}</td>
      <td className="px-3 py-2.5 text-right">{amount(row.gross_sales)}</td>
      {deduction && <td className="px-3 py-2.5 text-right">{amount(row.deductions[deduction] ?? "0.00")}</td>}
      <td className="px-3 py-2.5 text-right font-medium">{amount(row.net_payout)}</td>
      <td className="px-3 py-2.5 text-right">{stated(row.stated_payout, "No total")}</td>
      <td className="px-3 py-2.5 text-right">{stated(row.bank_amount, "Not confirmed")}</td>
      <td className="px-3 py-2.5">
        {row.held_rows > 0 ? (
          <>
            <StatusBadge status="estimated" label={`${rowsText(row.held_rows)} held`} />
            <span className="mt-1 block text-xs text-muted-foreground"><Money value={row.held_amount} /> held</span>
          </>
        ) : <span className="num text-xs whitespace-nowrap text-muted-foreground">{rowsText(row.converted_rows)}, none held</span>}
      </td>
      <td className="px-3 py-2.5">
        {row.is_counted ? (
          <>
            <StatusBadge {...BALANCE[result]} />
            {result === "failed" && row.difference && (
              <span className="mt-1 block text-xs text-muted-foreground">Difference <Money value={row.difference} /></span>
            )}
          </>
        ) : <span className="text-xs">Not checked</span>}
      </td>
      <td className="px-3 py-2.5 pr-5 text-right">
        <Link
          href={`/uploads?result=${encodeURIComponent(row.upload_id)}`} aria-label={`Details of ${name}`}
          className="text-xs font-medium text-primary-ink underline-offset-4 hover:underline"
        >
          Details
        </Link>
      </td>
    </tr>
  );
}
