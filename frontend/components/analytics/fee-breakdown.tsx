"use client";

import { useId } from "react";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { DEDUCTION_LABEL, formatCount, formatPercent, IS_FEE, isZero } from "@/lib/analytics";
import { toPlotFils } from "@/lib/money";
import type { Analytics, DeductionKey } from "@/lib/types";
import { BarList } from "./bar-list";
import { Legend, Tip } from "./chart-parts";

const FEE = "var(--chart-costs)";
const OTHER = "var(--status-incomplete)";

interface FeeBreakdownProps {
  data: Analytics;
  picked: DeductionKey | null;
  onPick: (key: DeductionKey) => void;
}

export function FeeBreakdown({ data, picked, onPick }: FeeBreakdownProps) {
  const id = useId();
  const { bank } = data.figures;
  const rows = data.deductions.filter(({ key, amount }) => !isZero(amount) || key === picked).map(({ key, amount, percent_of_sales }) => {
    const share = percent_of_sales === null ? undefined : formatPercent(percent_of_sales);
    return {
      key, label: DEDUCTION_LABEL[key], sub: share && `${share} of sales`,
      parts: IS_FEE.has(key) ? { fee: toPlotFils(amount), other: 0 } : { fee: 0, other: toPlotFils(amount) },
      figure: <Money value={amount} currency={false} />,
      tip: (
        <Tip
          title={DEDUCTION_LABEL[key]}
          lines={[
            { label: toPlotFils(amount) < 0 ? "Added to the payout" : "Taken from the payout", color: IS_FEE.has(key) ? FEE : OTHER, amount },
            ...(share ? [{ label: "Share of gross sales", text: share }] : []),
          ]}
        />
      ),
    };
  });
  return (
    <Card aria-labelledby={`${id}-title`} className="flex min-w-0 flex-col">
      <h2 id={`${id}-title`} className="font-semibold">From Gross Sales to Payout</h2>
      <p className="text-xs text-muted-foreground">AED taken out on the way. A minus sign means it was added. Pick one to add it to the table.</p>
      {rows.length === 0 ? <p className="mt-4 text-sm text-muted-foreground">Nothing was taken out in this range.</p> : (
        <>
          <div className="my-3">
            <Legend items={[{ label: "In the fee drag", color: FEE }, { label: "Not in it", color: OTHER }]} />
          </div>
          <BarList
            rows={rows} parts={[{ key: "fee", color: FEE }, { key: "other", color: OTHER }]} picked={picked}
            onPick={(key) => onPick(key as DeductionKey)} title="What was taken from gross sales. The amounts stand beside the bars."
          />
        </>
      )}
      <dl className="mt-auto grid grid-cols-[1fr_auto] gap-y-1 pt-4 text-xs [&>dd]:text-right [&>dt]:text-muted-foreground">
        <dt>Gross sales</dt><dd><Money value={data.figures.gross_sales.amount} /></dd>
        {!isZero(data.vat_on_sales_in_payout) && (
          <><dt>VAT on sales, on lines of its own</dt><dd><Money value={data.vat_on_sales_in_payout} /></dd></>
        )}
        <dt className="border-t pt-1 font-medium text-foreground!">Net payout, after all of the above</dt>
        <dd className="border-t pt-1 font-medium"><Money value={data.figures.net_payout.amount} /></dd>
        <dt>Confirmed at the bank</dt>
        <dd>{bank.amount === null ? <span className="text-muted-foreground">Not confirmed yet</span> : <Money value={bank.amount} />}</dd>
        {bank.difference !== null && (
          <>
            <dt>Difference, for {formatCount(bank.confirmed_statements)} of {formatCount(bank.statements)} statements</dt>
            <dd><Money value={bank.difference} /></dd>
          </>
        )}
      </dl>
    </Card>
  );
}
