"use client";

import { ArrowRight, Landmark, Undo2 } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { useSession } from "@/components/session/session-provider";
import { Card } from "@/components/shared/card";
import { Cell, DataTable, Head, RowHead, Under } from "@/components/shared/data-table";
import { HeroMoney } from "@/components/shared/figure";
import { Currency, Money, useCurrency } from "@/components/shared/money";
import { ReportPage } from "@/components/shared/report-page";
import { NoFigure, Stat } from "@/components/shared/stat";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { BALANCE, formatCount, isZero, rowsText } from "@/lib/analytics";
import { api } from "@/lib/api";
import { PAYOUT_CHECK } from "@/lib/navigation";
import { formatDate, formatPeriod } from "@/lib/period";
import { MARKETPLACE_LABEL, type DataStatus, type Payout, type PayoutPage, type PayoutState } from "@/lib/types";
import { ConfirmDialog } from "./confirm-dialog";

const STATE: Record<PayoutState, { status: DataStatus; label: string }> = {
  confirmed: { status: "matched", label: "Confirmed" },
  differs: { status: "discrepancy", label: "Bank differs" },
  waiting: { status: "incomplete", label: "Not confirmed" },
  no_deposit_due: { status: "complete", label: "No deposit due" },
  unknown: { status: "incomplete", label: "Not known to this page" },
};
export const EXPECTED_FROM: Record<Payout["expected_from"], string> = {
  statement: "Total stated by the statement",
  account_statement: "Total on the statement of account",
  list: "Amount on Noon's list of payouts",
  worked_out: "Sum of the rows, because no report states a total",
  export: "Payout row of a transactions export",
  unknown: "From a report",
};

export const Payouts = () => (
  <ReportPage
    load={api.getPayouts} what="payouts"
    isEmpty={(data: PayoutPage) => data.payouts.length === 0 && data.planned.length === 0}
  >
    {(data, reload) => <Page data={data} reload={reload} />}
  </ReportPage>
);

const payoutKey = (row: Payout) => `${row.account_id} ${row.payout_ref} ${row.origin}`;
const some = (count: number, one: string) => `${formatCount(count)} ${one}${count === 1 ? "" : "s"}`;

function Page({ data, reload }: { data: PayoutPage; reload: () => void }) {
  const canEdit = useSession()?.organization.role !== "viewer";
  const { totals } = data;
  const [open, setOpen] = useState<Payout | null>(null);
  const [done, setDone] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const currency = useCurrency()!; // set by the page around this
  const title = useRef<HTMLHeadingElement>(null);
  // The list and a statement can hold the same money, so the difference is that of confirmed payouts only
  const isOff = totals.difference !== null && data.payouts.some((row) => row.origin !== "list" && row.state === "differs");

  function finish(text: string) {
    setOpen(null);
    setError(null);
    setDone(text);
    reload();
    title.current?.focus();
  }
  async function takeBack(row: Payout) {
    if (busy) return;
    setBusy(true);
    try {
      await api.takeBackPayout(row, currency);
      finish(`The confirmation of ${row.payout_ref} is taken back. It stays in the history.`);
    } catch (cause) {
      setDone("");
      setError(cause instanceof Error ? cause.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <Stat
          title="Expected at the bank" foot={some(totals.payouts, "payout")}
          info={<p>What the reports say each payout is. Where no report states a total, it is the sum of its rows, with held rows whose amount could be read.</p>}
        >
          <HeroMoney value={totals.expected} />
        </Stat>
        <Stat
          title="Received, as you confirmed" foot={<>{formatCount(totals.confirmed)} of {some(totals.payouts, "payout")}</>}
          info={<p>Only what a member read from the bank statement and entered here. The app has no connection to a bank.</p>}
        >
          {totals.received === null ? <NoFigure>Nothing confirmed yet</NoFigure> : <HeroMoney value={totals.received} />}
        </Stat>
        <Stat
          title="Difference" info={<p>Received, less what was expected for the same payouts. A payout that is not confirmed is not in it.</p>}
          foot={totals.difference === null ? "For confirmed payouts" : isOff
            ? <StatusBadge status="discrepancy" label="Bank differs" />
            : <StatusBadge status="matched" label="All confirmed ones match" />}
        >
          {totals.difference === null ? <NoFigure>Nothing to compare yet</NoFigure> : <HeroMoney value={totals.difference} />}
        </Stat>
        <Stat
          title="Still to confirm" foot={totals.waiting > 0
            ? <StatusBadge status="incomplete" label={`${some(totals.waiting, "payout")} waiting`} />
            : "Nothing waits"}
          info={(
            <>
              <p>Payouts above zero that nobody has compared with the bank.</p>
              {totals.listed_only > 0 && (
                <p>
                  {some(totals.listed_only, "payout")} of <Money value={totals.listed_only_amount} /> only
                  {totals.listed_only === 1 ? " stands" : " stand"} on Noon&apos;s list and {totals.listed_only === 1 ? "is" : "are"} in no
                  total here, because another report can hold the same money.
                </p>
              )}
            </>
          )}
        >
          <HeroMoney value={totals.waiting_amount} />
        </Stat>
      </div>

      <Card aria-labelledby="payouts-title" className="@container min-w-0 p-0">
        <div className="px-5 pt-5 pb-3 @max-xl:px-4">
          <h2 id="payouts-title" ref={title} tabIndex={-1} className="font-semibold outline-none">Payouts and Bank Deposits</h2>
          <p className="text-xs text-muted-foreground"><Currency />. Compare each payout with your bank statement. Confirming changes no other figure.</p>
          <p role="status" className="text-sm font-medium text-status-complete-ink">{done}</p>
          {error && <p role="alert" className="text-sm text-status-discrepancy-ink">{error}</p>}
        </div>
        {data.payouts.length === 0
          ? <p className="border-t px-5 py-10 text-center text-sm text-muted-foreground">No payout in this range.</p>
          : (
            <DataTable
              label="Table of payouts"
              head={(
                <>
                  <Head first>Payout</Head>
                  <Head from="wide">Paid on</Head>
                  <Head isNumber>Expected</Head>
                  <Head isNumber from="small">At the bank</Head>
                  <Head from="medium">{PAYOUT_CHECK}</Head>
                  <Head from="small">Bank</Head>
                  <Head><span className="sr-only">Actions</span></Head>
                </>
              )}
            >
              {data.payouts.map((row) => (
                <PayoutRow
                  key={payoutKey(row)} row={row} canEdit={canEdit} busy={busy}
                  onConfirm={() => { setDone(""); setError(null); setOpen(row); }} onTakeBack={() => void takeBack(row)}
                />
              ))}
            </DataTable>
          )}
      </Card>

      {(!isZero(totals.reserve_held) || !isZero(totals.reserve_released) || data.planned.length > 0) && <Reserves data={data} />}
      {open && <ConfirmDialog payout={open} onClose={() => setOpen(null)} onDone={finish} onChanged={reload} />}
    </>
  );
}

function PayoutRow({ row, canEdit, busy, onConfirm, onTakeBack }: {
  row: Payout; canEdit: boolean; busy: boolean; onConfirm: () => void; onTakeBack: () => void;
}) {
  const said = row.confirmation;
  const state = <StatusBadge {...STATE[row.state]} />;
  const check = row.origin === "statement"
    ? <StatusBadge {...BALANCE[row.report_check]} />
    : <span className="text-xs text-muted-foreground">{row.origin === "list" ? "No statement saved" : "Not checked"}</span>;
  const bank = said && (
    <>
      <Money value={said.bank_amount} currency={false} />
      <Under>on <span className="num whitespace-nowrap">{formatDate(said.received_on)}</span></Under>
      {!isZero(said.difference) && <Under>Off by <Money value={said.difference} currency={false} /></Under>}
    </>
  );
  return (
    <tr>
      <RowHead>
        <Link
          href={`/uploads?result=${encodeURIComponent(row.upload_id)}`}
          className="num inline-block min-h-6 font-medium break-all underline-offset-4 hover:text-primary-ink hover:underline"
        >
          {row.payout_ref}
        </Link>
        <Under>{MARKETPLACE_LABEL[row.marketplace]}, {row.account}</Under>
        <Under>
          <span className="num">{row.period_start ? formatPeriod({ from: row.period_start, to: row.ended_on }) : `Ended ${formatDate(row.ended_on)}`}</span>
        </Under>
        {row.paid_on && <Under from="wide">Paid on <span className="num">{formatDate(row.paid_on)}</span></Under>}
        <Under from="small"><span className="mt-1 block">{state}</span></Under>
        {row.origin === "statement" && row.report_check !== "passed" && (
          <Under from="medium"><span className="mt-1 block">{PAYOUT_CHECK}: {BALANCE[row.report_check].label.toLowerCase()}</span></Under>
        )}
        {row.origin === "list" && <Under from="medium">No statement saved</Under>}
        {row.taken_back.length > 0 && (
          <details className="mt-1 text-xs text-muted-foreground">
            <summary className="cursor-pointer rounded-sm">{some(row.taken_back.length, "earlier confirmation")}</summary>
            <ul className="mt-1 space-y-0.5">
              {row.taken_back.map((old) => (
                <li key={old.confirmed_at}><Money value={old.bank_amount} /> on <span className="num">{formatDate(old.received_on)}</span>, taken back</li>
              ))}
            </ul>
          </details>
        )}
      </RowHead>
      <Cell from="wide" className="num whitespace-nowrap">
        {row.paid_on ? formatDate(row.paid_on) : <span className="font-sans text-xs text-muted-foreground">Not stated</span>}
      </Cell>
      <Cell isNumber className="font-medium">
        <Money value={row.expected} currency={false} />
        {row.expected_from === "worked_out" && <Under>Sum of rows</Under>}
        {row.held_rows > 0 && <Under>{rowsText(row.held_rows)} held</Under>}
        {said && <Under from="small">Bank <Money value={said.bank_amount} currency={false} /></Under>}
      </Cell>
      <Cell isNumber from="small">{bank ?? <span className="text-xs text-muted-foreground">Not entered</span>}</Cell>
      <Cell from="medium">
        {check}
        {row.report_check === "failed" && row.report_difference && <Under>Off by <Money value={row.report_difference} /></Under>}
      </Cell>
      <Cell from="small">{state}</Cell>
      <Cell isNumber className="py-1.5 pr-3 @max-xl:pr-2">
        {canEdit && (said ? (
          <Button
            variant="ghost" size="icon-sm" disabled={busy} onClick={onTakeBack} title="Take back"
            aria-label={`Take back the confirmation of ${row.payout_ref}`}
          >
            <Undo2 aria-hidden />
          </Button>
        ) : row.state !== "no_deposit_due" && (
          <Button variant="outline" size="sm" onClick={onConfirm} aria-label={`Confirm ${row.payout_ref} at the bank`}>
            <Landmark aria-hidden className="@xs:@max-3xl:hidden" /> <span className="@max-xs:hidden">Confirm</span>
          </Button>
        ))}
      </Cell>
    </tr>
  );
}

const PLANNED: Record<PayoutPage["planned"][number]["state"], { status: DataStatus; label: string }> = {
  pending: { status: "estimated", label: "Pending" }, done: { status: "complete", label: "Done" },
  rejected: { status: "discrepancy", label: "Rejected" }, unknown: { status: "incomplete", label: "Not clear" },
};

function Reserves({ data }: { data: PayoutPage }) {
  const { totals, planned } = data;
  return (
    <Card aria-labelledby="reserves-title" className="min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 id="reserves-title" className="font-semibold">Reserves and Schedules</h2>
        <Link href="/analytics" className="inline-flex min-h-6 items-center gap-1 text-xs font-medium text-primary-ink underline-offset-4 hover:underline">
          Every step in Analytics <ArrowRight className="size-3.5" aria-hidden />
        </Link>
      </div>
      <dl className="mt-3 grid max-w-md grid-cols-[1fr_auto] gap-y-1.5 text-sm [&>dd]:text-right [&>dt]:text-muted-foreground">
        <dt>Held back on these statements</dt><dd><Money value={totals.reserve_held} /></dd>
        <dt>Released on these statements</dt><dd><Money value={totals.reserve_released} /></dd>
      </dl>
      {planned.length > 0 && (
        <>
          <h3 className="mt-4 text-sm font-medium">From your reserve and payout schedules</h3>
          <p className="text-xs text-muted-foreground">They repeat what statements say, so they are in no total.</p>
          <ul className="mt-2 divide-y border-t text-sm">
            {planned.map((row, place) => (
              <li key={`${row.record_ref} ${row.happened_on} ${place}`} className="flex items-start justify-between gap-3 py-2">
                <div className="min-w-0">
                  <p className="font-medium break-all">{row.kind === "reserve" ? "Reserve" : "Payout"}{row.record_ref && ` ${row.record_ref}`}</p>
                  <p className="text-xs text-muted-foreground">
                    {MARKETPLACE_LABEL[row.marketplace]}, <span className="num">{formatDate(row.happened_on)}</span>
                    {row.status_text && `, "${row.status_text}"`}
                  </p>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  {row.amount === null ? <span className="text-xs text-muted-foreground">No amount</span> : <Money value={row.amount} />}
                  <StatusBadge {...PLANNED[row.state]} />
                </div>
              </li>
            ))}
          </ul>
          {data.planned_total > planned.length && (
            <p className="text-xs text-muted-foreground">The newest {formatCount(planned.length)} of {formatCount(data.planned_total)}.</p>
          )}
        </>
      )}
    </Card>
  );
}
