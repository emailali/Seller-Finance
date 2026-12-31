"use client";

import { useId } from "react";
import {
  Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { Card } from "@/components/shared/card";
import { Currency, Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { formatCount, formatFilsTick, isZero } from "@/lib/analytics";
import { toPlotFils } from "@/lib/money";
import { formatDay, formatPeriod } from "@/lib/period";
import type { Analytics, AnalyticsPoint, DataStatus } from "@/lib/types";
import { AXIS_TICK, Legend, Note, Tip } from "./chart-parts";
import type { PointsProps } from "./payout-trend";

const SALES = "var(--chart-sales)";
const FEES = "var(--chart-costs)";
const linesText = (lines: number) => `${formatCount(lines)} ${lines === 1 ? "line" : "lines"}`;

interface VatOverviewProps extends Omit<PointsProps, "areMonths" | "picked"> {
  vat: Analytics["figures"]["vat"];
}

export function VatOverview({ vat, points, onPick }: VatOverviewProps) {
  const id = useId();
  const rows = points.filter((point) => point.statements > 0).map((point) => ({
    point, axis: formatDay(point.to), sales: toPlotFils(point.vat_on_sales), fees: toPlotFils(point.vat_on_fees),
  }));
  const hasVat = points.some((point) => !isZero(point.vat_on_sales) || !isZero(point.vat_on_fees));
  return (
    <Card aria-labelledby={`${id}-title`} className="flex min-w-0 flex-col">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id={`${id}-title`} className="font-semibold">VAT in the Reports</h2>
          <p className="text-xs text-muted-foreground"><Currency /> charged on sales and inside marketplace fees</p>
        </div>
        <StatusBadge status={vat.status} />
      </div>
      <div className="mt-3"><Legend items={[{ label: "VAT on sales", color: SALES }, { label: "VAT in fees", color: FEES }]} /></div>
      {hasVat ? (
        <div className="mt-4 h-52 cursor-pointer xl:h-auto xl:min-h-52 xl:flex-1">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={rows} barGap={2} barCategoryGap="28%" margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
              title="VAT on sales and in fees. The table view of the payout trend lists every figure."
              onClick={({ activeTooltipIndex }) => {
                const row = rows[Number(activeTooltipIndex ?? NaN)];
                if (row) onPick(row.point);
              }}
            >
              <CartesianGrid vertical={false} stroke="var(--border)" strokeOpacity={0.7} />
              <XAxis dataKey="axis" tickLine={false} axisLine={false} minTickGap={36} tickMargin={12} height={32} tick={AXIS_TICK} />
              <YAxis width={44} tickCount={4} tickMargin={8} tickLine={false} axisLine={false} tickFormatter={formatFilsTick} tick={AXIS_TICK} />
              <ReferenceLine y={0} stroke="var(--input)" />
              <Tooltip
                isAnimationActive={false} cursor={{ fill: "var(--subtle)" }}
                content={({ active, payload }) => {
                  const point = active ? (payload?.[0]?.payload as { point: AnalyticsPoint } | undefined)?.point : undefined;
                  return point ? (
                    <Tip
                      title={formatPeriod(point)}
                      lines={[
                        { label: "VAT on sales", color: SALES, amount: point.vat_on_sales },
                        { label: "VAT in fees", color: FEES, amount: point.vat_on_fees },
                      ]}
                      badges={point.lines_without_vat_facts > 0
                        ? [{ status: "incomplete", label: `Unknown for ${linesText(point.lines_without_vat_facts)}` }]
                        : []}
                    />
                  ) : null;
                }}
              />
              <Bar dataKey="sales" fill={SALES} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} />
              <Bar dataKey="fees" fill={FEES} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <p className="mt-3 grid h-52 place-items-center rounded-lg border border-dashed px-6 text-center text-sm text-muted-foreground">
          No report in this range states any VAT. It is not worked out from a rate.
        </p>
      )}
      <Tiers vat={vat} />
    </Card>
  );
}

const INVOICE: Record<Analytics["figures"]["vat"]["invoiced"]["state"], { status: DataStatus; label: string }> = {
  no_invoice: { status: "incomplete", label: "No tax invoice saved" },
  matches: { status: "matched", label: "Matches the statements" },
  within_range: { status: "estimated", label: "Within the range" },
  differs: { status: "discrepancy", label: "Does not match" },
  unknown: { status: "incomplete", label: "Not known to this page" },
};

/** How sure each figure is, the surest source first. A range is never shown as one figure. */
function Tiers({ vat }: { vat: Analytics["figures"]["vat"] }) {
  const { invoiced } = vat;
  const unknown = vat.lines_without_vat_facts;
  const row = "flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1";
  return (
    <div className="mt-auto pt-4 text-xs text-muted-foreground [&>section]:border-t [&>section]:py-2.5 [&>section:last-child]:pb-0">
      <section aria-label="Reported in the exports">
        <h3 className="font-medium text-foreground">Reported in the exports</h3>
        <dl className="mt-1 space-y-1">
          <div className={row}><dt>VAT on sales</dt><dd className="text-foreground"><Money value={vat.on_sales} /></dd></div>
          <div className={row}><dt>VAT in fees</dt><dd className="text-foreground"><Money value={vat.on_fees} /></dd></div>
        </dl>
      </section>
      <section aria-label="Checked with tax invoices" className="space-y-1.5">
        <div className={row}>
          <h3 className="font-medium text-foreground">Checked with tax invoices</h3>
          <StatusBadge {...INVOICE[invoiced.state]} />
        </div>
        {invoiced.vat === null ? (
          <p>Upload the tax invoices for fees as a CSV or Excel file to check the VAT in fees.</p>
        ) : (
          <>
            <p>
              <span className="num">{formatCount(invoiced.invoices)}</span> {invoiced.invoices === 1 ? "invoice states" : "invoices state"}{" "}
              <Money value={invoiced.vat} className="text-foreground" /> of VAT in fees.
              {invoiced.difference !== null && !isZero(invoiced.difference) && (
                <> That differs from the statements by <Money value={invoiced.difference} className="text-foreground" />.</>
              )}
            </p>
            <p>This compares two documents of the marketplace. It does not show what was paid to the tax authority.</p>
          </>
        )}
      </section>
      {unknown > 0 && (
        <section aria-label="Incomplete, so a range" className="space-y-1.5">
          <div className={row}>
            <h3 className="font-medium text-foreground">Incomplete, so a range</h3>
            <StatusBadge status="incomplete" label={`Unknown for ${linesText(unknown)}`} />
          </div>
          <dl className="grid grid-cols-[1fr_auto] gap-y-1.5 [&>dd]:text-right [&>dd]:text-foreground">
            <dt>VAT on sales is between</dt>
            <dd><Money value={vat.on_sales_lowest} /> and <Money value={vat.on_sales_highest} /></dd>
            <dt>VAT in fees is between</dt>
            <dd><Money value={vat.on_fees_lowest} /> and <Money value={vat.on_fees_highest} /></dd>
          </dl>
          <Note summary="Why a range">
            The reports do not settle the VAT of {linesText(unknown)}:{" "}
            <Money value={vat.sales_without_vat_facts} className="text-foreground" /> of sales and refunds, and{" "}
            <Money value={vat.fees_without_vat_facts} className="text-foreground" /> of fees. They are in neither
            figure. The range is what they could add or take off at the standard rate.
          </Note>
        </section>
      )}
      {!isZero(vat.withheld) && (
        <section aria-label="Kept by the marketplace">
          <Note
            summary={(
              <>
                <StatusBadge status="estimated" label="VAT held" /> <Money value={vat.withheld} className="text-foreground" /> kept
                by the marketplace
              </>
            )}
          >
            The marketplace kept this VAT on sales. The reports do not show whether it was paid to the tax authority.
          </Note>
        </section>
      )}
    </div>
  );
}
