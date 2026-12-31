import { ChevronRight, ListFilter, PencilLine, RefreshCw, X } from "lucide-react";
import Link from "next/link";
import { useId } from "react";
import { Card } from "@/components/shared/card";
import { Currency, Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Tag } from "@/components/shared/tag";
import { Button } from "@/components/ui/button";
import {
  BALANCE, DEDUCTION_LABEL, formatCount, isZero, NOT_COUNTED_LABEL, overallBalance, rowsText, statementKey, statementName,
} from "@/lib/analytics";
import { PAYOUT_CHECK } from "@/lib/navigation";
import { formatDate } from "@/lib/period";
import { MARKETPLACE_LABEL, type Analytics, type AnalyticsStatement, type DeductionKey } from "@/lib/types";
import { REPORT } from "@/lib/uploads";
import { cn } from "@/lib/utils";

// Statement, net payout and the state of the check always show. As the card narrows, the other columns give way in
// this order: bank and date, stated total and rows, then sales and check. What they held moves under the figures that stay.
const FROM_SMALL = "@max-xl:hidden";
const FROM_MEDIUM = "@max-4xl:hidden";
const FROM_WIDE = "@max-5xl:hidden";
const UNDER_SMALL = "@xl:hidden";
const UNDER_MEDIUM = "@4xl:hidden";
const UNDER_WIDE = "@5xl:hidden";

interface StatementsTableProps {
  data: Analytics;
  deduction: DeductionKey | null;
  picked: string | null;
  onClear: () => void;
  /** Shows the orders that a statement pays for. */
  onOrders?: (id: string, name: string) => void;
}

export function StatementsTable({ data, deduction, picked, onClear, onOrders }: StatementsTableProps) {
  const id = useId();
  const chosen = data.statements.filter((row) => statementKey(row) === picked);
  const rows = chosen.length > 0 ? chosen : data.statements;
  const head = "px-3 py-2 font-medium @max-xl:px-2 whitespace-nowrap";
  return (
    <Card aria-labelledby={`${id}-title`} className="@container min-w-0 p-0">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 pt-5 pb-3">
        <div>
          <h2 id={`${id}-title`} className="font-semibold">Statements and Reconciliation</h2>
          <p className="text-xs text-muted-foreground">
            <Currency />. Held rows are in none of the payouts. {PAYOUT_CHECK} compares the rows of a report with the payout.
          </p>
        </div>
        {(chosen.length > 0 || deduction) && (
          <Button variant="outline" size="sm" onClick={onClear}>
            <X aria-hidden />
            {chosen.length > 0 ? "Show every statement" : `Hide ${DEDUCTION_LABEL[deduction!].toLowerCase()}`}
          </Button>
        )}
      </div>
      <div className="max-h-[30rem] overflow-auto border-t" tabIndex={0} role="region" aria-label="Table of statements">
        <table className="w-full text-sm @max-[19rem]:[&_th_span]:whitespace-normal">
          <thead className="sticky top-0 z-10 bg-subtle text-xs">
            <tr>
              <th scope="col" className={cn(head, "pl-5 text-left @max-xl:pl-4")}>Statement</th>
              <th scope="col" className={cn(head, "text-left", FROM_WIDE)}>Ended</th>
              <th scope="col" className={cn(head, "text-right", FROM_SMALL)}>Gross sales</th>
              {deduction && <th scope="col" className={cn(head, "text-right")}>{DEDUCTION_LABEL[deduction]}</th>}
              <th scope="col" className={cn(head, "text-right")}>Net payout</th>
              <th scope="col" className={cn(head, "text-right", FROM_MEDIUM)}>Report states</th>
              <th scope="col" className={cn(head, "text-right", FROM_WIDE)}>Bank</th>
              <th scope="col" className={cn(head, "text-left", FROM_SMALL)}>{PAYOUT_CHECK}</th>
              <th scope="col" className={cn(head, "text-left", FROM_MEDIUM)}>Rows</th>
              <th scope="col" className="w-9"><span className="sr-only">Details</span></th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {rows.map((row) => <Row key={statementKey(row)} row={row} deduction={deduction} onOrders={onOrders} />)}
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

function Row({ row, deduction, onOrders }: {
  row: AnalyticsStatement; deduction: DeductionKey | null; onOrders: StatementsTableProps["onOrders"];
}) {
  const { id } = row;
  const name = statementName(row);
  const isMoney = row.id !== null;
  const amount = (value: string) =>
    isMoney ? <Money value={value} currency={false} /> : <span className="text-xs font-normal whitespace-nowrap text-muted-foreground">Not counted</span>;
  const stated = (value: string | null, none: string) =>
    value !== null
      ? <Money value={value} currency={false} />
      : row.is_counted && <span className="text-xs whitespace-nowrap text-muted-foreground">{none}</span>;
  const cell = "px-3 py-2.5 @max-xl:px-2";
  const under = "mt-0.5 block text-xs font-normal whitespace-nowrap text-muted-foreground";
  return (
    <tr className={cn("align-top hover:bg-subtle", !row.is_counted && "text-muted-foreground")}>
      <th scope="row" className={cn(cell, "pl-5 text-left font-normal @max-xl:pl-4")}>
        <span className="num block font-medium break-all text-foreground">{name}</span>
        <span className="block text-xs text-muted-foreground">{MARKETPLACE_LABEL[row.marketplace]}, {row.account}</span>
        <span className={cn("block text-xs text-muted-foreground", FROM_SMALL)}>{REPORT[row.report_type].title}</span>
        <span className={cn("num", under, UNDER_WIDE)}>{formatDate(row.ended_on)}</span>
        {row.not_counted && <span className="block text-xs text-muted-foreground">{NOT_COUNTED_LABEL[row.not_counted]}</span>}
        <span className={cn("mt-1.5 block", UNDER_SMALL)}><Check row={row} /></span>
        {row.held_rows > 0 && <span className={cn("mt-1.5 block", UNDER_MEDIUM)}><Held row={row} /></span>}
        <ByHand row={row} />
      </th>
      <td className={cn(cell, "num whitespace-nowrap", FROM_WIDE)}>{formatDate(row.ended_on)}</td>
      <td className={cn(cell, "text-right", FROM_SMALL)}>{amount(row.gross_sales)}</td>
      {deduction && <td className={cn(cell, "text-right")}>{amount(row.deductions[deduction] ?? "0.00")}</td>}
      <td className={cn(cell, "text-right font-medium")}>
        {amount(row.net_payout)}
        {isMoney && <span className={cn(under, UNDER_SMALL)}>Sales <Money value={row.gross_sales} currency={false} /></span>}
        {row.stated_payout !== null && (
          <span className={cn(under, UNDER_MEDIUM)}>Stated <Money value={row.stated_payout} currency={false} /></span>
        )}
        {row.bank_amount !== null && (
          <span className={cn(under, UNDER_WIDE)}>Bank <Money value={row.bank_amount} currency={false} /></span>
        )}
      </td>
      <td className={cn(cell, "text-right", FROM_MEDIUM)}>{stated(row.stated_payout, "No total")}</td>
      <td className={cn(cell, "text-right", FROM_WIDE)}>{stated(row.bank_amount, "Not confirmed")}</td>
      <td className={cn(cell, FROM_SMALL)}><Check row={row} /></td>
      <td className={cn(cell, FROM_MEDIUM)}>
        {row.held_rows > 0
          ? <Held row={row} />
          : <span className="num text-xs whitespace-nowrap text-muted-foreground">{rowsText(row.converted_rows)}, none held</span>}
      </td>
      <td className="py-1.5 pr-3 text-right @max-xl:pr-1">
        <span className="flex items-end justify-end @max-5xl:flex-col">
          {onOrders && id && row.is_counted && (
            <button
              type="button" aria-label={`Orders of ${name}`} title="Its orders" onClick={() => onOrders(id, name)}
              className="inline-grid size-7 place-items-center rounded-md text-muted-foreground hover:bg-primary-tint hover:text-primary-ink"
            >
              <ListFilter className="size-4" aria-hidden />
            </button>
          )}
          <Link
            href={`/uploads?result=${encodeURIComponent(row.upload_id)}`} aria-label={`Details of ${name}`} title="Details"
            className="inline-grid size-7 place-items-center rounded-md text-muted-foreground hover:bg-primary-tint hover:text-primary-ink"
          >
            <ChevronRight className="size-4" aria-hidden />
          </Link>
        </span>
      </td>
    </tr>
  );
}

function Check({ row }: { row: AnalyticsStatement }) {
  if (!row.is_counted) return <span className="text-xs">Not checked</span>;
  const result = overallBalance(row);
  return (
    <>
      <StatusBadge {...BALANCE[result]} />
      {result === "failed" && row.difference && (
        <span className="mt-1 block text-xs text-muted-foreground">Difference <Money value={row.difference} /></span>
      )}
    </>
  );
}

/** Always in sight, because these are not what the first reading of the report said. */
function ByHand({ row }: { row: AnalyticsStatement }) {
  if (row.manual_rows === 0 && !row.is_rebuilt) return null;
  return (
    <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
      {row.manual_rows > 0 && <Tag icon={PencilLine}>{rowsText(row.manual_rows)} by hand</Tag>}
      {row.is_rebuilt && <Tag icon={RefreshCw}>Rebuilt</Tag>}
      {!isZero(row.typed_amount) && (
        <span className="text-xs text-muted-foreground"><Money value={row.typed_amount} /> typed in, not checked</span>
      )}
    </span>
  );
}

function Held({ row }: { row: AnalyticsStatement }) {
  return (
    <>
      <StatusBadge status="estimated" label={`${rowsText(row.held_rows)} held`} />
      <span className="mt-1 block text-xs text-muted-foreground"><Money value={row.held_amount} /> held</span>
    </>
  );
}
