"use client";

import { Link2, PencilLine } from "lucide-react";
import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { Card } from "@/components/shared/card";
import { Cell, DataTable, Head, RowHead, Under } from "@/components/shared/data-table";
import { HeroFigure, HeroMoney, Range } from "@/components/shared/figure";
import { InfoTip } from "@/components/shared/info-tip";
import { Currency, Money } from "@/components/shared/money";
import { ReportPage } from "@/components/shared/report-page";
import { NoFigure, Stat } from "@/components/shared/stat";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatCount } from "@/lib/analytics";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/period";
import { MARKETPLACE_LABEL, type CostState, type DataStatus, type Product, type ProductPage } from "@/lib/types";
import { ProductDialog } from "./product-dialog";

const STATE: Record<CostState, { status: DataStatus; label: string }> = {
  known: { status: "complete", label: "Cost known" },
  partly: { status: "incomplete", label: "Partly known" },
  no_cost: { status: "incomplete", label: "No cost" },
  no_quantity: { status: "incomplete", label: "Needs orders export" },
  counted_earlier: { status: "complete", label: "Counted earlier" },
  not_sold: { status: "complete", label: "Not sold here" },
  unknown: { status: "incomplete", label: "Not known to this page" },
};
const some = (count: number, one: string) => `${formatCount(count)} ${one}${count === 1 ? "" : "s"}`;
export const productKey = (product: Product) =>
  product.id ?? `${product.listings[0].account_id} ${product.listings[0].sku}`;

export const Products = () => (
  <ReportPage
    load={api.getProducts} what="products"
    isEmpty={(data: ProductPage) => data.statements === 0 && data.products.length === 0}
  >
    {(data, reload) => <Page data={data} reload={reload} />}
  </ReportPage>
);

function Page({ data, reload }: { data: ProductPage; reload: () => void }) {
  const { totals } = data;
  const [open, setOpen] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const wanted = useDeferredValue(search).trim().toLowerCase();
  const rows = data.products.filter((product) => product.listings.some(({ sku }) => sku.toLowerCase().includes(wanted)));
  // Saving a first cost gives the product an id, so it is found again by its codes
  const chosen = data.products.find((product) => product.listings.some((code) => `${code.account_id} ${code.sku}` === open));
  const missing = [
    totals.items_without_cost > 0 && `${some(totals.items_without_cost, "sold item")} without a cost`,
    totals.items_without_quantity > 0 && `${some(totals.items_without_quantity, "sold item")} without a quantity`,
    totals.items_without_product > 0 && `${some(totals.items_without_product, "sold item")} without a product code`,
  ].filter((text) => text !== false);
  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <Stat
          title="Contribution after marketplace costs" foot="Same as on the Overview page"
          info={<p>Net sales less marketplace fees, both without VAT. While the VAT of a line is not known, it is a range.</p>}
        >
          <HeroFigure value={totals.contribution} />
        </Stat>
        <Stat
          title="Product costs entered" foot={`${some(totals.products_sold, "product")} sold`}
          info={(
            <>
              <p>The cost of a unit on the day of the sale, times the units on your orders exports.</p>
              <p>The cost of a refunded item stays in, because no report says whether you could sell it again.</p>
            </>
          )}
        >
          <HeroMoney value={totals.product_costs} />
        </Stat>
        <Stat
          title="Contribution after product costs"
          info={<p>It is empty until every sold item has a cost and a quantity. It is before your own expenses, so it is not a profit.</p>}
          foot={totals.contribution_after_product_costs ? "Before your expenses" : missing[0] && <StatusBadge status="incomplete" label="Missing COGS" />}
        >
          {totals.contribution_after_product_costs
            ? <HeroFigure value={totals.contribution_after_product_costs} />
            : <NoFigure>{missing.length > 0 ? missing.join(", ") : "No statement ended in this range"}</NoFigure>}
        </Stat>
        <Stat
          title="Not tied to a product" foot="Part of the contribution"
          info={<p>Lines that name no product, such as storage and advertising. They are in the contribution above and in no row below.</p>}
        >
          <HeroFigure value={totals.not_by_product} />
        </Stat>
      </div>

      {totals.items_without_quantity > 0 && (
        <Card className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 text-sm">
          <StatusBadge status="incomplete" label="Needs orders export" />
          <p className="min-w-0 flex-1 basis-60 text-muted-foreground">
            Statements do not say how many units an order had. Upload the orders report for {some(totals.items_without_quantity, "sold item")}.
          </p>
          <Button asChild variant="outline" size="sm"><Link href="/uploads">Open Uploads</Link></Button>
        </Card>
      )}

      <Card aria-labelledby="products-title" className="@container min-w-0 p-0">
        <div className="flex flex-wrap items-end justify-between gap-3 px-5 pt-5 pb-3 @max-xl:px-4">
          <div>
            <h2 id="products-title" className="flex items-center gap-2 font-semibold">
              Products
              <InfoTip about="this table">
                <p>One row for each product code of an account, or for codes that you joined. Those without a cost come first.</p>
                <p>Figures are without VAT and on statements that ended in this range.</p>
              </InfoTip>
            </h2>
            <p className="text-xs text-muted-foreground"><Currency />, without VAT.</p>
          </div>
          <Input
            value={search} onChange={(event) => setSearch(event.target.value)} aria-label="Find a product code" type="search"
            placeholder="Find a product code" className="h-8 w-full text-sm sm:w-60"
          />
        </div>
        {rows.length === 0 ? (
          <p className="border-t px-5 py-10 text-center text-sm text-muted-foreground">
            {wanted ? "No product code fits." : "No line in this range names a product."}
          </p>
        ) : (
          <DataTable
            label="Table of products"
            head={(
              <>
                <Head first>Product</Head>
                <Head isNumber from="medium">Units</Head>
                <Head isNumber from="wide">Net sales</Head>
                <Head isNumber from="small">Contribution</Head>
                <Head isNumber from="medium">Product costs</Head>
                <Head isNumber>After costs</Head>
                <Head><span className="sr-only">Cost</span></Head>
              </>
            )}
          >
            {rows.map((product) => (
              <Row
                key={productKey(product)} product={product} canChange={data.can_change}
                onOpen={() => setOpen(`${product.listings[0].account_id} ${product.listings[0].sku}`)}
              />
            ))}
          </DataTable>
        )}
        {data.products_total > data.products.length && (
          <p className="num border-t px-5 py-3 text-xs text-muted-foreground">
            The first {formatCount(data.products.length)} of {formatCount(data.products_total)}. The figures above count them all.
          </p>
        )}
      </Card>
      {chosen && (
        <ProductDialog
          key={open} product={chosen} products={data.products} canChange={data.can_change}
          onClose={() => setOpen(null)} onChanged={reload}
        />
      )}
    </>
  );
}

const Between = ({ value }: { value: Product["net_sales"] }) => <Range value={value} currency={false} />;

function Row({ product, canChange, onOpen }: { product: Product; canChange: boolean; onOpen: () => void }) {
  const { listings, costs, contribution_after_product_costs: after } = product;
  const state = <StatusBadge {...STATE[product.cost_state]} />;
  const units = product.sold_items === 0 ? "None here" : product.units === null ? "Not known" : formatCount(product.units);
  const name = listings[0].sku;
  return (
    <tr>
      <RowHead>
        {listings.map((code) => (
          <span key={`${code.account_id} ${code.sku}`} className="block not-first:mt-1">
            <span className="num font-medium break-all">{code.sku}</span>
            <Under>{MARKETPLACE_LABEL[code.marketplace]}, {code.account}</Under>
          </span>
        ))}
        <span className="mt-1.5 flex flex-wrap gap-1.5">
          {state}
        </span>
        {product.items_counted_earlier > 0 && (
          <Under>{some(product.items_counted_earlier, "order")} started on an earlier statement, where the units and their cost count</Under>
        )}
        {product.same_code_as && canChange && (
          <Under><Link2 className="mr-1 inline size-3.5" aria-hidden />Same code in {MARKETPLACE_LABEL[product.same_code_as.marketplace]}. Join them under Cost.</Under>
        )}
        {costs[0] && <Under>Unit cost <Money value={costs[0].unit_cost} /> from <span className="num whitespace-nowrap">{formatDate(costs[0].effective_from)}</span></Under>}
        <Under from="medium">Units: <span className="num">{units}</span></Under>
      </RowHead>
      <Cell isNumber from="medium">
        <span className="num whitespace-nowrap">{units}</span>
        {product.items_without_quantity > 0 && product.units !== null && <Under>{some(product.items_without_quantity, "item")} without</Under>}
      </Cell>
      <Cell isNumber from="wide"><Between value={product.net_sales} /></Cell>
      <Cell isNumber from="small"><Between value={product.contribution} /></Cell>
      <Cell isNumber from="medium"><Money value={product.product_costs} currency={false} /></Cell>
      <Cell isNumber className="font-medium">
        {after ? <Between value={after} /> : <span className="text-xs font-normal text-muted-foreground">Not known</span>}
        <Under from="small">Before costs <Between value={product.contribution} /></Under>
      </Cell>
      <Cell isNumber className="py-1.5 pr-3 @max-xl:pr-2">
        <Button
          variant={costs.length === 0 && canChange ? "outline" : "ghost"} size="sm" onClick={onOpen}
          aria-label={`${canChange ? costs.length > 0 ? "Change the cost" : "Enter a cost" : "Cost history"} of ${name}`}
        >
          <PencilLine aria-hidden /> <span className="@max-3xl:sr-only">Cost</span>
        </Button>
      </Cell>
    </tr>
  );
}
