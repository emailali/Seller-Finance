"use client";

import { Archive, Download, FileSpreadsheet, LoaderCircle } from "lucide-react";
import { useState } from "react";
import { useSession } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EXPORT_KINDS, exportsApi, type ExportKind } from "@/lib/api";
import { saveFile } from "@/lib/download";
import { formatPeriod } from "@/lib/period";
import { MARKETPLACE_LABEL } from "@/lib/types";
import { useFilters } from "./filters-provider";

const LABEL: Record<ExportKind, { name: string; note: string }> = {
  "statement-lines": { name: "Statement lines", note: "Every row behind the net payout" },
  orders: { name: "Orders", note: "One row for each product of an order" },
  payouts: { name: "Payouts", note: "With what you confirmed at the bank" },
  products: { name: "Products", note: "Contribution and unit costs" },
  "held-rows": { name: "Held rows", note: "With the reason for each" },
  expenses: { name: "Expenses", note: "Both marketplaces" },
};

/** Files with the same range and marketplace as the page. */
export function ExportMenu() {
  const session = useSession();
  const { period, marketplace, currency } = useFilters();
  const [preparing, setPreparing] = useState(false);
  const [said, setSaid] = useState<{ text: string; isProblem: boolean } | null>(null);
  if (!exportsApi || !session) return null;
  const client = exportsApi;

  async function run(what: string, name: string, load: () => Promise<Blob>) {
    if (preparing) return;
    setPreparing(true);
    setSaid({ text: `Preparing ${what}…`, isProblem: false });
    try {
      saveFile(await load(), name);
      setSaid({ text: `${what} downloaded.`, isProblem: false });
    } catch (cause) {
      setSaid({ text: cause instanceof Error ? cause.message : "The file could not be prepared.", isProblem: true });
    } finally {
      setPreparing(false);
    }
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" aria-label="Export" aria-busy={preparing} className="max-sm:w-9 max-sm:px-0">
            {preparing
              ? <LoaderCircle aria-hidden className="animate-spin motion-reduce:animate-none" />
              : <Download aria-hidden />}
            <span className="max-sm:hidden">Export</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-68">
          <DropdownMenuLabel>
            CSV files
            <span className="block text-xs font-normal text-muted-foreground">
              <span className="num">{formatPeriod(period)}</span>, {MARKETPLACE_LABEL[marketplace]}{currency && `, ${currency}`}
            </span>
          </DropdownMenuLabel>
          {EXPORT_KINDS.map((kind) => (
            <DropdownMenuItem
              key={kind} disabled={preparing}
              onSelect={() => void run(
                LABEL[kind].name, `ledgerpulse-${kind}${currency ? `-${currency}` : ""}-${period.from}-to-${period.to}.csv`,
                () => client.exportTable(kind, { ...period, marketplace, ...(currency && { currency }) }),
              )}
            >
              <FileSpreadsheet aria-hidden />
              <span>{LABEL[kind].name}<span className="block text-xs text-muted-foreground">{LABEL[kind].note}</span></span>
            </DropdownMenuItem>
          ))}
          {session.organization.role === "owner" && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                disabled={preparing}
                onSelect={() => void run("All records", "ledgerpulse-all-records.zip", () => client.exportEverything())}
              >
                <Archive aria-hidden />
                <span>All records<span className="block text-xs text-muted-foreground">ZIP file, all dates. Owners only</span></span>
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {said && (
        <p
          role={said.isProblem ? "alert" : "status"}
          className={said.isProblem ? "w-full text-right text-xs text-status-discrepancy-ink" : "sr-only"}
        >
          {said.text}
        </p>
      )}
    </>
  );
}
