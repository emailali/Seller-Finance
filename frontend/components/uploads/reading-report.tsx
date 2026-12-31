"use client";

import { TriangleAlert } from "lucide-react";
import { useId, useState } from "react";
import { Card } from "@/components/shared/card";
import { InCurrency, Money, useInCurrency } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CLASSIFICATION_LABEL } from "@/lib/analytics";
import { CLASSIFICATIONS } from "@/lib/codes";
import { PAYOUT_CHECK } from "@/lib/navigation";
import { formatDate, formatPeriod } from "@/lib/period";
import type { Balance, Classification, DataStatus, LineTotal, Reading, Replaces, UploadFile } from "@/lib/types";
import { formatCount, ignoredLabel, LINE_LABEL, refusalText, rowsText, SIDE_LABEL, SIDE_STATE_LABEL } from "@/lib/uploads";
import { cn } from "@/lib/utils";

/** What to call a file, by its id. */
export type FileName = (id: string) => string;

const FIRST = 10;

export interface Column<T> {
  header: string;
  cell: (row: T) => React.ReactNode;
  isNumber?: boolean;
}

export function Table<T>({ caption, columns, rows, first = FIRST }: {
  caption: string; columns: Column<T>[]; rows: T[]; first?: number;
}) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, first);
  return (
    <>
      {/* The focus lets the arrow keys scroll a table that is still wider than its card. */}
      <div
        role="region" aria-label={caption} tabIndex={0}
        className={cn("-mx-1 overflow-x-auto px-1", columns.length > 3 && "stack-rows")}
      >
        <table role="table" className="w-full text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead role="rowgroup">
            <tr role="row" className="border-b text-xs text-muted-foreground">
              {columns.map(({ header, isNumber }) => (
                <th
                  key={header} role="columnheader" scope="col"
                  className={cn("py-1.5 pr-4 font-medium last:pr-0", isNumber ? "text-right" : "text-left")}
                >
                  {header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody role="rowgroup">
            {shown.map((row, index) => (
              <tr key={index} role="row" className="border-b align-top last:border-0">
                {columns.map(({ header, cell, isNumber }) => (
                  <td
                    key={header} role="cell" data-label={header}
                    className={cn("py-1.5 pr-4 last:pr-0", isNumber && "num text-right whitespace-nowrap")}
                  >
                    <div className="min-w-0">{cell(row)}</div>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > shown.length && (
        <Button variant="ghost" size="sm" className="mt-1" onClick={() => setAll(true)}>
          Show all {formatCount(rows.length)}
        </Button>
      )}
    </>
  );
}

const Sub = ({ children }: { children: React.ReactNode }) => (
  <h4 className="mt-5 mb-1.5 text-xs font-medium text-muted-foreground">{children}</h4>
);

const lineColumns = (named: (label: string) => string): Column<LineTotal>[] => [
  { header: "Type", cell: (line) => LINE_LABEL[line.line_type] },
  { header: "Lines", cell: (line) => formatCount(line.lines), isNumber: true },
  { header: named("Amount"), cell: (line) => <Money value={line.amount} currency={false} />, isNumber: true },
];

function Converted({ reading: { rows, converted } }: { reading: Reading }) {
  const named = useInCurrency();
  const { totals, payouts, orders, side_records: sides, costs } = converted;
  const ignored = Object.entries(rows.ignored);
  return (
    <Card aria-labelledby="converted-title" className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="converted-title" className="font-semibold">Converted</h3>
        <StatusBadge status="complete" label="Understood" />
      </div>
      <p className="num mt-2 text-2xl font-semibold">{rowsText(rows.converted)}</p>
      <p className="mt-1 text-sm text-muted-foreground">
        {ignored.length > 0
          ? `Left out on purpose: ${ignored.map(([reason, count]) => `${ignoredLabel(reason)} (${formatCount(count)})`).join(", ")}.`
          : "These amounts are as the report prints them."}
      </p>
      {totals.length > 0 && (
        <>
          <Sub>Totals by type</Sub>
          <Table caption="Converted totals by type" columns={lineColumns(named)} rows={totals} />
          <p className="mt-2 text-xs text-muted-foreground">None of these amounts is a profit.</p>
        </>
      )}
      {orders && (
        <>
          <Sub>Orders</Sub>
          <dl className="space-y-1.5 text-sm">
            {([
              ["Orders", formatCount(orders.orders)], ["Units", formatCount(orders.quantity)],
              ["Order value", orders.without_price === orders.orders && orders.orders > 0
                ? <span key="p" className="font-sans text-muted-foreground">Not in this export</span> : <Money key="p" value={orders.item_price} />],
              ...(orders.discount == null ? [] : [["Seller discount, not taken off", <Money key="d" value={orders.discount} />] as const]),
              ["Item tax", <Money key="t" value={orders.vat} />],
            ] as const).map(([label, value]) => (
              <div key={label} className="flex justify-between gap-4">
                <dt>{label}</dt>
                <dd className="num">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-2 text-xs text-muted-foreground">It is not known yet whether the order value includes VAT.</p>
        </>
      )}
      {costs && (
        <>
          <Sub>Product costs</Sub>
          <p className="text-sm">{formatCount(costs.products)} {costs.products === 1 ? "product has" : "products have"} a cost for one unit.</p>
          <p className="mt-2 text-xs text-muted-foreground">
            The first cost of a product applies to all of its sales. A different one later applies from the day you save it.
          </p>
        </>
      )}
      {payouts.length > 0 && (
        <>
          <Sub>Payouts stated by the marketplace</Sub>
          <Table
            caption="Converted payouts" rows={payouts}
            columns={[
              { header: "Payout", cell: (payout) => <span className="num">{payout.payout_ref}</span> },
              { header: "Paid on", cell: (payout) => (payout.paid_on ? formatDate(payout.paid_on) : "Not stated") },
              {
                header: named("Amount"), isNumber: true,
                cell: (payout) => <Money value={payout.amount} currency={false} />,
              },
            ]}
          />
          <p className="mt-2 text-xs text-muted-foreground">Not checked against your bank.</p>
        </>
      )}
      {sides.length > 0 && (
        <>
          <Sub>Records of this list</Sub>
          <Table
            caption="Converted records of this list" rows={sides}
            columns={[
              {
                header: "Type",
                cell: ({ kind, state }) => (
                  <>
                    {SIDE_LABEL[kind]}
                    <span className="block text-xs text-muted-foreground">{SIDE_STATE_LABEL[state]}</span>
                  </>
                ),
              },
              { header: "Rows", cell: (side) => formatCount(side.rows), isNumber: true },
              {
                header: named("Amount"), isNumber: true,
                cell: (side) => side.rows_without_amount === side.rows
                  ? <span className="font-sans text-muted-foreground">Not stated</span>
                  : <Money value={side.amount} currency={false} />,
              },
            ]}
          />
          <p className="mt-2 text-xs text-muted-foreground">
            They are compared with the statements. They change no payout, because the statements have the same money.
          </p>
        </>
      )}
      {rows.converted === 0 && <p className="mt-4 text-sm">No row could be converted.</p>}
    </Card>
  );
}

function Held({ held }: { held: Reading["held_for_review"] }) {
  return (
    <Card aria-labelledby="held-title" className={cn("min-w-0", held.rows > 0 && "border-status-estimated/50")}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="held-title" className="font-semibold">Held for review</h3>
        {held.rows > 0
          ? <StatusBadge status="estimated" label="Needs review" />
          : <StatusBadge status="complete" label="Nothing held" />}
      </div>
      <p className="num mt-2 text-2xl font-semibold">{rowsText(held.rows)}</p>
      {held.rows === 0 ? (
        <p className="mt-1 text-sm text-muted-foreground">Every row was understood.</p>
      ) : (
        <>
          <p className="mt-1 text-sm text-muted-foreground">
            <Money value={held.amount} className="font-medium text-foreground" /> in all, in none of the converted totals.
          </p>
          <Sub>Why they are held</Sub>
          <ul className="divide-y text-sm">
            {held.reasons.map(({ reason, detail, rows, amount }) => (
              <li key={`${reason} ${detail}`} className="flex items-start justify-between gap-4 py-2 first:pt-0">
                <span className="min-w-0">
                  {detail} <span className="text-xs whitespace-nowrap text-muted-foreground">{rowsText(rows)}</span>
                </span>
                <Money value={amount} />
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}

type Statement = Reading["converted"]["statements"][number];

const BALANCE: Record<Balance, { status: DataStatus; label: string }> = {
  passed: { status: "matched", label: "Matches stated total" },
  failed: { status: "discrepancy", label: "Does not match" },
  not_possible: { status: "incomplete", label: "Cannot be checked" },
};
const FACT: Record<string, string> = {
  period_start: "start date", period_end: "end date", paid_on: "payout date", total: "total", currency: "currency",
};

const statedPeriod = ({ period_start: from, period_end: to, period_is_from_rows: guessed }: Statement) => {
  if (!from && !to) return "Dates not stated";
  const text = from && to ? formatPeriod({ from, to }) : from ? `From ${formatDate(from)}` : `Until ${formatDate(to!)}`;
  return guessed ? `${text}, taken from the rows` : text;
};

const amountOrNone = (value: string | null) =>
  value === null ? <span className="font-sans text-muted-foreground">Not stated</span> : <Money value={value} currency={false} />;

function Statements({ statements }: { statements: Statement[] }) {
  const uncheckable = statements.some(({ balance }) => balance === "not_possible");
  return (
    <Card aria-labelledby="balance-title" className="min-w-0">
      <h3 id="balance-title" className="font-semibold">{PAYOUT_CHECK}: the file against the payout</h3>
      <p className="mt-1 mb-3 text-sm text-muted-foreground">
        All rows, held ones included, against the total that the report states. A gap is shown and never evened out.
        {uncheckable && " Without a clear stated total there is nothing to compare, so that is not a pass."}
      </p>
      <Table
        caption={`${PAYOUT_CHECK} for each statement`} rows={statements}
        columns={[
          {
            header: "Statement",
            cell: (statement) => (
              <>
                <span className="num wrap-anywhere">{statement.statement_ref ?? "No number"}</span>
                <span className="block text-xs text-muted-foreground">{statedPeriod(statement)}</span>
                {statement.rows_without_date > 0 && (
                  <span className="block text-xs text-muted-foreground">
                    <span className="num">{statement.rows_without_date}</span>
                    {statement.rows_without_date === 1 ? " row has" : " rows have"} no date, so only the statement period is known
                  </span>
                )}
                {statement.unclear.length > 0 && (
                  <span className="block text-xs text-status-estimated-ink">
                    Unclear in the file, so not used: {statement.unclear.map((fact) => FACT[fact] ?? fact).join(", ")}
                  </span>
                )}
              </>
            ),
          },
          { header: "Rows add up to", cell: (statement) => <Money value={statement.read_total} currency={false} />, isNumber: true },
          { header: "Of that, held", cell: (statement) => <Money value={statement.held_amount} currency={false} />, isNumber: true },
          { header: "Report states", cell: (statement) => amountOrNone(statement.stated_total), isNumber: true },
          { header: "Difference", cell: (statement) => amountOrNone(statement.difference), isNumber: true },
          { header: PAYOUT_CHECK, cell: (statement) => <StatusBadge {...BALANCE[statement.balance]} /> },
        ]}
      />
    </Card>
  );
}

function HeldRows({ held, fileName }: { held: Reading["held_for_review"]; fileName: FileName }) {
  const named = useInCurrency();
  return (
    <Card aria-labelledby="held-rows-title" className="min-w-0">
      <h3 id="held-rows-title" className="font-semibold">The held rows</h3>
      <p className="mt-1 mb-3 text-sm text-muted-foreground">
        {held.rows > held.items.length
          ? `The first ${formatCount(held.items.length)} of ${formatCount(held.rows)}.`
          : "Row numbers are those of the file."}
      </p>
      <Table
        caption="Rows held for review" rows={held.items}
        columns={[
          {
            header: "Where",
            cell: (item) => (
              <>
                <span className="num whitespace-nowrap">Row {item.row_number}</span>
                <span className="block text-xs wrap-anywhere text-muted-foreground">
                  {fileName(item.file_id)}{item.sheet && `, sheet ${item.sheet}`}
                </span>
              </>
            ),
          },
          { header: "Label", cell: (item) => <span className="wrap-anywhere">{item.label ?? "None"}</span> },
          { header: "Order", cell: (item) => <span className="num whitespace-nowrap">{item.order_ref ?? "None"}</span> },
          { header: "Why", cell: (item) => <span className="block xl:min-w-52">{item.detail}</span> },
          {
            header: named("Amount"), isNumber: true,
            cell: (item) => item.amount === null
              ? <span className="font-sans text-muted-foreground">Unreadable</span>
              : <Money value={item.amount} currency={false} />,
          },
        ]}
      />
    </Card>
  );
}

/** Earlier imports that this upload takes the place of. */
export function Replaced({ replaces, isDone }: { replaces: Replaces; isDone: boolean }) {
  const { statements, order_lines: orders, side_records: sides } = replaces;
  if (statements.length === 0 && orders === 0 && sides === 0) return null;
  return (
    <Card aria-labelledby="replaces-title" className="min-w-0 border-status-estimated/50">
      <h3 id="replaces-title" className="flex items-center gap-2 font-semibold">
        <TriangleAlert className="size-4 shrink-0 text-status-estimated" aria-hidden />
        {isDone ? "This replaced earlier imports" : "Saving this replaces earlier imports"}
      </h3>
      <p className="mt-1 text-sm text-muted-foreground">
        The earlier version stays in the history and {isDone ? "no longer counts" : "will no longer count"}.
        {orders > 0 && ` That includes ${formatCount(orders)} order ${orders === 1 ? "line" : "lines"}.`}
        {sides > 0 && ` That includes ${formatCount(sides)} ${sides === 1 ? "record" : "records"} of an earlier list.`}
      </p>
      {statements.length > 0 && (
        <div className="mt-3">
          <Table
            caption="Replaced statements" rows={statements}
            columns={[
              { header: "Statement", cell: (item) => <span className="num wrap-anywhere">{item.statement_ref}</span> },
              { header: "Earlier lines", cell: (item) => formatCount(item.lines), isNumber: true },
              { header: "Earlier total", cell: (item) => <InCurrency code={item.currency}><Money value={item.total} /></InCurrency>, isNumber: true },
            ]}
          />
        </div>
      )}
    </Card>
  );
}

/** What can be done about a file that was left out, or about its dates. Missing if this browser no longer has the files. */
export interface FileActions {
  /** Files that the server did not accept at all. */
  notSent: { name: string; reason: string }[];
  /** The full sentence of the server, by file id. */
  reasons: Record<string, string>;
  onMatch: (fileId: string) => void;
  onReadAlone: (fileId: string) => void;
  onReplace: (fileId: string) => void;
  onDates?: (monthFirst: boolean) => void;
  canRead: boolean;
}

/** Files that were left out, and what was odd about the others. Neither stopped the upload. */
function FileNotes({ reading, files, fileName, actions }: {
  reading: Reading; files: UploadFile[]; fileName: FileName; actions?: FileActions;
}) {
  const refused = files.filter((file) => file.refused_code !== null);
  const notSent = actions?.notSent ?? [];
  if (refused.length + notSent.length + reading.file_notes.length === 0) return null;
  const canRead = actions?.canRead === true;
  const button = (label: string, name: string, onClick: () => void) => (
    <Button variant="outline" size="sm" className="mt-1.5 mr-2 flex" aria-label={`${label}: ${name}`} onClick={onClick}>{label}</Button>
  );
  const help = (file: UploadFile) => {
    if (!canRead || !actions) return null;
    const name = fileName(file.id);
    if (file.refused_code === "unknown_report") return button("Match its columns", name, () => actions.onMatch(file.id));
    if (file.refused_code === "already_processed") return button("Replace anyway", name, () => actions.onReplace(file.id));
    if (file.refused_code === "other_report") return button("Read it on its own", name, () => actions.onReadAlone(file.id));
    return null;
  };
  return (
    <Card aria-labelledby="file-notes-title" className="min-w-0 border-status-estimated/50">
      <h3 id="file-notes-title" className="flex items-center gap-2 font-semibold">
        <TriangleAlert className="size-4 shrink-0 text-status-estimated" aria-hidden />
        About these files
      </h3>
      <ul className="mt-2 space-y-2.5 text-sm pointer-coarse:[&_button]:min-h-11">
        {notSent.map(({ name, reason }) => (
          <li key={name} className="wrap-anywhere"><span className="font-medium">{name}</span> was not accepted, and nothing of it is used. {reason}</li>
        ))}
        {refused.map((file) => (
          <li key={file.id} className="wrap-anywhere">
            <span className="font-medium">{fileName(file.id)}</span> was set aside, and nothing of it is used. {actions?.reasons[file.id] ?? refusalText(file.refused_code)}
            {help(file)}
          </li>
        ))}
        {canRead && actions?.onDates && files.length > 1 && refused.some(({ refused_code: code }) => code === "unknown_report" || code === "other_report") && (
          <li className="text-xs text-muted-foreground">
            Matching columns or reading a file on its own opens another upload. This one waits under Earlier uploads.
          </li>
        )}
        {reading.file_notes.map(({ file_id, code, detail }) => (
          <li key={`${file_id} ${code}`} className="wrap-anywhere">
            <span className="font-medium">{fileName(file_id)}:</span> {detail}
            {canRead && actions?.onDates && (code === "day_first" || code === "month_first") && button(
              code === "day_first" ? "Read the month first" : "Read the day first", fileName(file_id),
              () => actions.onDates!(code === "day_first"),
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

const NAMED = CLASSIFICATIONS.filter((name) => name !== "unmapped");

/** Lines that count in the payout under a label that the app does not know. */
function UnmappedLabels({ labels, chosen, onChoose }: {
  labels: Reading["converted"]["unmapped_labels"]; chosen?: ReadonlyMap<string, Classification>;
  onChoose?: (label: string, what: Classification | null) => void;
}) {
  const id = useId();
  if (labels.length === 0) return null;
  return (
    <Card aria-labelledby={`${id}-title`} className="min-w-0">
      <h3 id={`${id}-title`} className="font-semibold">Labels the app does not know</h3>
      <p className="mt-1 mb-2 max-w-prose text-sm text-muted-foreground">
        These lines are converted and count in the payout as &quot;{LINE_LABEL.unmapped}&quot;, never as a sale, a fee or a refund.
        {onChoose && " Say what a label is, and it is saved that way as your decision."}
      </p>
      <ul className="divide-y text-sm">
        {labels.map(({ label, rows, amount }, index) => (
          <li key={label ?? ""} className="grid gap-x-4 gap-y-1.5 py-2.5 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
            <div className="min-w-0">
              <p id={`${id}-${index}`} className="font-medium wrap-anywhere">{label ?? "(empty)"}</p>
              <p className="num text-xs text-muted-foreground">{rowsText(rows)}, <Money value={amount} /></p>
            </div>
            {onChoose && label && (
              <Select value={chosen?.get(label) ?? "unmapped"} onValueChange={(what) => onChoose(label, what === "unmapped" ? null : (what as Classification))}>
                <SelectTrigger aria-label={`What ${label} is`} className="w-full sm:w-64"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="unmapped">{LINE_LABEL.unmapped}</SelectItem>
                  {NAMED.map((name) => <SelectItem key={name} value={name}>{CLASSIFICATION_LABEL[name]}</SelectItem>)}
                </SelectContent>
              </Select>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Both sides of a reading, next to each other. The same for a preview and for what was saved. */
export function ReadingReport({ reading, files, fileName, heldRows, review, actions, labels, onLabel }: {
  reading: Reading; files: UploadFile[]; fileName: FileName;
  /** Takes the place of the list of held rows. */
  heldRows?: React.ReactNode;
  /** Goes directly below that list. */
  review?: React.ReactNode;
  actions?: FileActions;
  labels?: ReadonlyMap<string, Classification>;
  onLabel?: (label: string, what: Classification | null) => void;
}) {
  const held = reading.held_for_review;
  const id = useId();
  return (
    <>
      <p className="text-sm text-muted-foreground">
        {rowsText(reading.rows.read)} read. Every one is either converted, held for review, or left out for a stated reason.
      </p>
      <FileNotes reading={reading} files={files} fileName={fileName} actions={actions} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Converted reading={reading} />
        <Held held={held} />
      </div>
      {reading.converted.statements.length > 0 && <Statements statements={reading.converted.statements} />}
      {held.items.length > 0 && (heldRows ?? <HeldRows held={held} fileName={fileName} />)}
      {held.rows > 0 && review}
      <UnmappedLabels labels={reading.converted.unmapped_labels} chosen={labels} onChoose={onLabel} />
      {reading.to_check_on_a_live_export.length > 0 && (
        <Card aria-labelledby={id}>
          <h3 id={id} className="font-semibold">Still to check with a real export</h3>
          <p className="mt-1 text-sm text-muted-foreground">
            The app was built with invented examples of this report. These points do not stop anything.
          </p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
            {reading.to_check_on_a_live_export.map(({ detail }) => <li key={detail}>{detail}</li>)}
          </ul>
        </Card>
      )}
    </>
  );
}
