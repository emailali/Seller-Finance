"use client";

import { ArrowRight } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { Card } from "@/components/shared/card";
import { Cell, DataTable, Head, RowHead, Under } from "@/components/shared/data-table";
import { HeroMoney } from "@/components/shared/figure";
import { InfoTip } from "@/components/shared/info-tip";
import { Currency, Money } from "@/components/shared/money";
import { ReportPage } from "@/components/shared/report-page";
import { NoFigure, Stat } from "@/components/shared/stat";
import { StatusBadge } from "@/components/shared/status-badge";
import { DEDUCTION_LABEL, formatCount, formatPercent, isZero, rowsText } from "@/lib/analytics";
import { api } from "@/lib/api";
import { isNegative, negate } from "@/lib/money";
import { MARKETPLACE_LABEL, type FeesPage } from "@/lib/types";

const FeeTrend = dynamic(() => import("./fee-trend").then((module) => module.FeeTrend), {
  ssr: false, loading: () => <div aria-hidden className="h-80 animate-pulse rounded-xl border bg-card motion-reduce:animate-none" />,
});

const share = (percent: string | null) => (percent === null ? null : `${formatPercent(percent)} of gross sales`);

export const Fees = () => (
  <ReportPage load={api.getFees} what="fees" isEmpty={(data: FeesPage) => data.statements === 0}>
    {(data) => <Page data={data} />}
  </ReportPage>
);

function Page({ data }: { data: FeesPage }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <Stat
          title="Marketplace fees"
          info={<p>The same fees as in the fee drag of Analytics, after fees that were given back. VAT that is printed apart from them is not in it.</p>}
          foot={<>{share(data.fees_percent) ?? "No sales to compare with"}{data.held_rows > 0 && <StatusBadge status="estimated" label={`${rowsText(data.held_rows)} held`} />}</>}
        >
          <HeroMoney value={data.fees} />
        </Stat>
        <Stat title="Refunds" info={<p>What refunds took back from your sales on these statements.</p>} foot={share(data.refunds_percent)}>
          <HeroMoney value={data.refunds} />
        </Stat>
        <Stat
          title="Fees given back" foot={<>of <Money value={data.charged} /> charged</>}
          info={<p>Fees that the marketplace returned, mostly with refunds. They are already taken off the fees.</p>}
        >
          <HeroMoney value={data.given_back} />
        </Stat>
        <Stat
          title="Charged above your usual rate" foot={data.compared_items > 0 ? `${formatCount(data.compared_items)} items compared` : undefined}
          info={(
            <>
              <p>Commission above what this account usually paid for the same product in this range. It is worth a look, and no proof of an error.</p>
              <p>The app does not know the rates that Amazon or Noon publish, and does not compare with them.</p>
            </>
          )}
        >
          {data.compared_items === 0 ? <NoFigure>Needs three sales of one product</NoFigure> : <HeroMoney value={data.unusual_above} />}
        </Stat>
      </div>
      <FeeTrend points={data.points} areMonths={data.points_are_months} />
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <Names data={data} />
        <Refunds data={data} />
      </div>
      <Unusual data={data} />
    </>
  );
}

const Title = ({ id, children, note, info }: { id: string; children: React.ReactNode; note: React.ReactNode; info?: React.ReactNode }) => (
  <div className="flex items-start justify-between gap-3 px-5 pt-5 pb-3 @max-xl:px-4">
    <div>
      <h2 id={id} className="font-semibold">{children}</h2>
      <p className="text-xs text-muted-foreground">{note}</p>
    </div>
    {info && <InfoTip about="this table">{info}</InfoTip>}
  </div>
);
const Nothing = ({ children }: { children: React.ReactNode }) => (
  <p className="border-t px-5 py-8 text-center text-sm text-muted-foreground">{children}</p>
);

function Names({ data }: { data: FeesPage }) {
  return (
    <Card aria-labelledby="names-title" className="@container min-w-0 p-0">
      <Title id="names-title" note={<><Currency />. Each fee under the name on the statement.</>}>Fees by Name</Title>
      {data.names.length === 0 ? <Nothing>No fee on these statements.</Nothing> : (
        <DataTable
          label="Table of fees"
          head={<><Head first>Fee</Head><Head isNumber from="small">Charged</Head><Head isNumber from="small">Given back</Head><Head isNumber last>Total</Head></>}
        >
          {data.names.map((row) => (
            <tr key={`${row.group} ${row.marketplace} ${row.name} ${row.is_by_hand}`}>
              <RowHead>
                <span className="font-medium break-words">{row.name ?? "Decided by hand"}</span>
                <Under>{DEDUCTION_LABEL[row.group]}, {MARKETPLACE_LABEL[row.marketplace]}, {formatCount(row.lines)} {row.lines === 1 ? "line" : "lines"}</Under>
              </RowHead>
              <Cell isNumber from="small"><Money value={row.charged} currency={false} /></Cell>
              <Cell isNumber from="small"><Money value={row.given_back} currency={false} /></Cell>
              <Cell isNumber className="pr-5 font-medium @max-xl:pr-4">
                <Money value={row.amount} currency={false} />
                {!isZero(row.given_back) && <Under from="small">Back <Money value={row.given_back} currency={false} /></Under>}
              </Cell>
            </tr>
          ))}
        </DataTable>
      )}
      {!isZero(data.vat_on_fees) && (
        <p className="flex justify-between gap-3 border-t px-5 py-3 text-xs text-muted-foreground @max-xl:px-4">
          VAT on fees, printed apart <Money value={data.vat_on_fees} />
        </p>
      )}
    </Card>
  );
}

function Refunds({ data }: { data: FeesPage }) {
  return (
    <Card aria-labelledby="refunds-title" className="@container min-w-0 p-0">
      <Title
        id="refunds-title" note={<><Currency />. The largest first.</>}
        info={<p>The share is of the sales of the same product in this range. A refund of an earlier sale counts here, so it can be above 100%.</p>}
      >
        Refunds by Product
      </Title>
      {data.refunded_products.length === 0 ? <Nothing>No refund on these statements.</Nothing> : (
        <DataTable
          label="Table of refunds"
          head={<><Head first>Product</Head><Head isNumber from="small">Sold</Head><Head isNumber from="small">Fees given back</Head><Head isNumber last>Refunded</Head></>}
        >
          {data.refunded_products.map((row) => (
            <tr key={`${row.marketplace} ${row.account} ${row.sku}`}>
              <RowHead>
                <span className="num font-medium break-all">{row.sku ?? "Product not named"}</span>
                <Under>
                  {row.marketplace ? `${MARKETPLACE_LABEL[row.marketplace]}, ${row.account}, ` : "No order named"}
                  {row.marketplace && `${formatCount(row.items)} ${row.items === 1 ? "order" : "orders"}`}
                </Under>
              </RowHead>
              <Cell isNumber from="small"><Money value={row.sold} currency={false} /></Cell>
              <Cell isNumber from="small"><Money value={row.fees_given_back} currency={false} /></Cell>
              <Cell isNumber className="pr-5 font-medium @max-xl:pr-4">
                <Money value={row.refunded} currency={false} />
                {row.percent_of_sales && <Under>{formatPercent(row.percent_of_sales)} of its sales</Under>}
              </Cell>
            </tr>
          ))}
        </DataTable>
      )}
      <More shown={data.refunded_products.length} total={data.refunded_products_total} />
    </Card>
  );
}

const More = ({ shown, total }: { shown: number; total: number }) => total > shown && (
  <p className="num border-t px-5 py-3 text-xs text-muted-foreground">The largest {formatCount(shown)} of {formatCount(total)}</p>
);

function Unusual({ data }: { data: FeesPage }) {
  return (
    <Card aria-labelledby="unusual-title" className="@container min-w-0 p-0">
      <Title
        id="unusual-title" note="Worth a look, and no proof of an error."
        info={(
          <>
            <p>Each sale is compared with the middle rate of the same product in the same account, once there are three. It shows here from 1 percentage point and <Currency /> 1.00 of difference.</p>
            <p>Orders with a refund, a held row or a decision by hand are left out. A change of category or price can explain a difference.</p>
          </>
        )}
      >
        Commission That Is Not the Usual One
      </Title>
      {data.unusual.length === 0 ? (
        <Nothing>
          {data.compared_items === 0
            ? "Nothing to compare yet. It takes three sales of one product in one account."
            : `All ${formatCount(data.compared_items)} compared items paid their usual rate.`}
        </Nothing>
      ) : (
        <DataTable
          label="Table of unusual commissions"
          head={<><Head first>Order and product</Head><Head isNumber from="medium">Sold</Head><Head isNumber from="small">Charged</Head><Head isNumber from="small">Usual</Head><Head isNumber last>Difference</Head></>}
        >
          {data.unusual.map((row) => (
            <tr key={`${row.account_id} ${row.order_ref} ${row.sku}`}>
              <RowHead>
                <span className="num font-medium break-all">{row.order_ref}</span>
                <Under><span className="num break-all">{row.sku}</span></Under>
                <Under>{MARKETPLACE_LABEL[row.marketplace]}, {row.account}</Under>
              </RowHead>
              <Cell isNumber from="medium"><Money value={row.sold} currency={false} /></Cell>
              <Cell isNumber from="small">
                <Money value={row.charged} currency={false} />
                {row.percent && <Under><span className="num">{formatPercent(row.percent)}</span></Under>}
              </Cell>
              <Cell isNumber from="small">
                {row.usual_percent && <span className="num">{formatPercent(row.usual_percent)}</span>}
                <Under>{formatCount(row.compared_items)} sales</Under>
              </Cell>
              <Cell isNumber className="pr-5 font-medium @max-xl:pr-4">
                <Money value={isNegative(row.difference) ? negate(row.difference) : row.difference} currency={false} />
                <Under>{isNegative(row.difference) ? "below usual" : "above usual"}</Under>
                {row.percent && row.usual_percent && (
                  <Under from="small"><span className="num whitespace-nowrap">{formatPercent(row.percent)}</span>, usual <span className="num">{formatPercent(row.usual_percent)}</span></Under>
                )}
              </Cell>
            </tr>
          ))}
        </DataTable>
      )}
      <More shown={data.unusual.length} total={data.unusual_total} />
      <p className="border-t px-5 py-3 text-xs @max-xl:px-4">
        <Link href="/analytics?orders=all" className="inline-flex min-h-6 items-center gap-1 font-medium text-primary-ink underline-offset-4 hover:underline">
          Look up an order in Analytics <ArrowRight className="size-3.5" aria-hidden />
        </Link>
      </p>
    </Card>
  );
}
