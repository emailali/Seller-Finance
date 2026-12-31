"use client";

import { useCallback } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Card } from "@/components/shared/card";
import { Cell, DataTable, Head, RowHead, Under } from "@/components/shared/data-table";
import { Currency, InCurrency, Money, useCurrency } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { useAsync } from "@/hooks/use-async";
import { formatCount, isZero } from "@/lib/analytics";
import { api } from "@/lib/api";
import { PAYOUT_CHECK } from "@/lib/navigation";
import { formatDate } from "@/lib/period";
import type { CheckOutcome, DataStatus, Reconciliation } from "@/lib/types";

const OUTCOME: Record<CheckOutcome, { status: DataStatus; label: string }> = {
  matches: { status: "matched", label: "Matches" },
  differs: { status: "discrepancy", label: "Does not match" },
  cannot_check: { status: "incomplete", label: "Cannot be checked" },
};
const STATE: Record<Exclude<Reconciliation["state"], "empty">, { status: DataStatus; label: string }> = {
  matches: { status: "matched", label: "Everything matches" },
  differs: { status: "discrepancy", label: "Something does not match" },
  incomplete: { status: "incomplete", label: "Some checks need a report" },
};
type Row = Reconciliation["payouts"][number];
const ARRIVAL: Record<Row["state"], { status: DataStatus; label: string }> = {
  arrived: { status: "matched", label: "At the bank" },
  amount_differs: { status: "discrepancy", label: "Amount differs" },
  not_due: { status: "complete", label: "Not due yet" },
  on_the_way: { status: "estimated", label: "On the way" },
  missing: { status: "discrepancy", label: "Not at the bank" },
  no_bank_statement: { status: "incomplete", label: "No bank statement" },
  unknown: { status: "incomplete", label: "Not known to this page" },
};
const FIRST = 20;

const Note = ({ children }: { children: React.ReactNode }) => <span className="text-xs text-muted-foreground">{children}</span>;
const plural = (count: number, one: string) => `${formatCount(count)} ${one}${count === 1 ? "" : "s"}`;

/** What the saved reports say about each other. It changes no figure, and confirms no payout for a member. */
export function MonthCheck() {
  const { period: { from, to }, marketplace, asked } = useFilters();
  const { data, error, retry } = useAsync(
    useCallback(() => api.getReconciliation({ from, to, marketplace, currency: asked }), [from, to, marketplace, asked]),
  );
  if (error)
    return (
      <Card role="alert" className="max-w-2xl">
        <h2 className="font-semibold">The month check could not be loaded</h2>
        <p className="mt-1 text-sm text-muted-foreground">{error}</p>
        <button type="button" className="mt-2 text-sm underline underline-offset-4" onClick={retry}>Try again</button>
      </Card>
    );
  if (!data || data.state === "empty") return null;
  return <InCurrency code={data.currency}><Checks data={data} /></InCurrency>;
}

function Checks({ data }: { data: Reconciliation }) {
  const { statements, payouts, orders, stock, balances } = data;
  const currency = useCurrency();
  return (
    <Card aria-labelledby="month-title" className="@container min-w-0 p-0">
      <div className="flex flex-wrap items-start justify-between gap-2 px-5 pt-5 pb-3 @max-xl:px-4">
        <div className="min-w-0">
          <h2 id="month-title" className="font-semibold">Month check</h2>
          <p className="max-w-prose text-xs text-muted-foreground">
            The saved reports compared with each other, in <Currency />. It changes no figure and confirms no payout.
          </p>
        </div>
        <StatusBadge {...STATE[data.state as keyof typeof STATE]} />
      </div>

      {statements.length > 0 && (
        <DataTable
          label="Each statement against the statement of account and the invoices"
          head={(
            <>
              <Head first>Statement</Head>
              <Head isNumber>Rows add up to</Head>
              <Head isNumber from="small">Account states</Head>
              <Head from="small">{PAYOUT_CHECK}</Head>
              <Head isNumber from="wide">Fees with VAT</Head>
              <Head isNumber from="wide">Invoiced</Head>
              <Head from="medium">Invoices</Head>
            </>
          )}
        >
          {statements.map((row) => (
            <tr key={`${row.account_id} ${row.statement_ref}`}>
              <RowHead>
                <span className="num font-medium break-all">{row.statement_ref}</span>
                <Under>Ended <span className="num">{formatDate(row.ended_on)}</span></Under>
                <Under from="small"><span className="mt-1 block"><StatusBadge {...OUTCOME[row.payout]} /></span></Under>
                {row.difference !== null && !isZero(row.difference) && <Under from="small">Off by <Money value={row.difference} currency={false} /></Under>}
                {row.invoices !== "matches" && <Under from="medium">Invoices: {OUTCOME[row.invoices].label.toLowerCase()}</Under>}
                {!row.is_saved && <Under>The statement itself is not saved</Under>}
                {row.held_rows > 0 && <Under>{plural(row.held_rows, "row")} held, in no total here</Under>}
              </RowHead>
              <Cell isNumber>{row.read === null ? <Note>Not saved</Note> : <Money value={row.read} currency={false} />}</Cell>
              <Cell isNumber from="small">{row.stated === null ? <Note>No total</Note> : <Money value={row.stated} currency={false} />}</Cell>
              <Cell from="small">
                <StatusBadge {...OUTCOME[row.payout]} />
                {row.difference !== null && !isZero(row.difference) && <Under>Off by <Money value={row.difference} currency={false} /></Under>}
              </Cell>
              <Cell isNumber from="wide">{row.charged === null ? <Note>Not saved</Note> : <Money value={row.charged} currency={false} />}</Cell>
              <Cell isNumber from="wide">{row.invoiced === null ? <Note>No invoices</Note> : <Money value={row.invoiced} currency={false} />}</Cell>
              <Cell from="medium">
                <StatusBadge {...OUTCOME[row.invoices]} />
                {row.invoice_difference !== null && !isZero(row.invoice_difference) && (
                  <Under>Off by <Money value={row.invoice_difference} currency={false} /></Under>
                )}
              </Cell>
            </tr>
          ))}
        </DataTable>
      )}

      {payouts.length > 0 && (
        <>
          <div className="border-t px-5 pt-4 pb-2 @max-xl:px-4">
            <h3 className="text-sm font-medium">Payouts on the bank statement</h3>
            <p className="text-xs text-muted-foreground">
              {plural(data.arrived, "payout")} at the bank, <Money value={data.arrived_amount} /> in all.
              {data.not_due > 0 && <> Not due yet: <Money value={data.not_due_amount} />.</>}
              {data.bank_until
                ? <> The bank statement ends on <span className="num">{formatDate(data.bank_until)}</span>.</>
                : " No bank statement is saved."}
            </p>
          </div>
          <DataTable
            label="Payouts compared with the bank statement"
            head={(
              <>
                <Head first>Payout</Head>
                <Head isNumber>Amount</Head>
                <Head isNumber from="small">At the bank</Head>
                <Head>State</Head>
              </>
            )}
          >
            {payouts.map((row, index) => (
              <tr key={index}>
                <RowHead>
                  <span className="num font-medium break-all">{row.statement_ref ?? row.bank_ref ?? "No number"}</span>
                  <Under>{row.is_sent ? "Sent" : "Due"} <span className="num">{formatDate(row.day)}</span></Under>
                  {row.statement_ref && row.bank_ref && row.state !== "arrived" && <Under><span className="num break-all">{row.bank_ref}</span></Under>}
                </RowHead>
                <Cell isNumber><Money value={row.amount} currency={false} /></Cell>
                <Cell isNumber from="small">
                  {row.received === null ? <Note>Not there</Note> : <Money value={row.received} currency={false} />}
                  {row.received_on && <Under>on <span className="num">{formatDate(row.received_on)}</span></Under>}
                </Cell>
                <Cell>
                  <StatusBadge {...ARRIVAL[row.state]} />
                  {row.by_amount && <Under>Found by its amount, not its number</Under>}
                </Cell>
              </tr>
            ))}
          </DataTable>
        </>
      )}

      <dl className="grid gap-px border-t bg-border sm:grid-cols-2 [&>div]:bg-card [&>div]:px-5 [&>div]:py-4 [&>div:last-child:nth-child(odd)]:sm:col-span-2">
        {balances.map((row) => (
          <div key={row.account_id}>
            <Check title={balances.length > 1 ? `Closing balance, ${row.account}` : "Closing balance"} outcome={row.outcome}>
              {row.closing === null ? "The account states none." : <><Money value={row.closing} /> stated.</>}{" "}
              {row.calculated === null
                ? "A statement or the opening balance is missing, so it cannot be worked out."
                : <>Opening balance, statements and payouts come to <Money value={row.calculated} />.</>}
            </Check>
          </div>
        ))}
        {orders ? (
          <div>
            <Check title="Delivered items" outcome={orders.outcome}>
              {orders.outcome === "cannot_check"
                ? `${formatCount(orders.delivered)} were delivered. Comparing them needs a statement in ${currency}.`
                : `${formatCount(orders.on_statements)} of ${formatCount(orders.delivered)} are on a statement.`}
              {orders.not_yet > 0 && ` ${formatCount(orders.not_yet)} came after the last statement.`}
              {orders.missing > 0 && ` ${formatCount(orders.missing)} ${orders.missing === 1 ? "is" : "are"} on none.`}
              {orders.items.length > 0 && (
                <details className="mt-1">
                  <summary className="cursor-pointer rounded-sm">Which ones</summary>
                  <ul className="mt-1 space-y-0.5 text-xs">
                    {orders.items.slice(0, FIRST).map((item) => (
                      <li key={item.item_ref ?? item.order_ref} className="break-all">
                        <span className="num">{item.item_ref ?? item.order_ref}</span>, delivered <span className="num">{formatDate(item.delivered_on)}</span>
                      </li>
                    ))}
                    {orders.missing > FIRST && <li>and {formatCount(orders.missing - FIRST)} more</li>}
                  </ul>
                </details>
              )}
            </Check>
          </div>
        ) : <div><Check title="Delivered items" outcome="cannot_check">Needs an orders export with delivery dates.</Check></div>}
        {stock ? (
          <div>
            <Check title="Paid for lost and damaged stock" outcome={stock.outcome}>
              <Money value={stock.amount} /> in {plural(stock.payments, "payment")}, of which {formatCount(stock.on_statements)} are on a statement.
              {!isZero(stock.difference) && <> Off by <Money value={stock.difference} />.</>}
              {stock.units_lost !== null && ` The count shows ${plural(stock.units_lost, "unit")} lost and ${formatCount(stock.units_found ?? 0)} found.`}
            </Check>
          </div>
        ) : <div><Check title="Paid for lost and damaged stock" outcome="cannot_check">Needs a stock reconciliation report.</Check></div>}
      </dl>
    </Card>
  );
}

function Check({ title, outcome, children }: { title: string; outcome: CheckOutcome; children: React.ReactNode }) {
  return (
    <>
      <dt className="flex flex-wrap items-center justify-between gap-2 text-sm font-medium">{title} <StatusBadge {...OUTCOME[outcome]} /></dt>
      <dd className="mt-1 text-sm text-muted-foreground">{children}</dd>
    </>
  );
}
