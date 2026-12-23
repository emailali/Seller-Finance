"use client";

import { ShieldCheck } from "lucide-react";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { isMockApi } from "@/lib/api";
import { navItemClass } from "./sidebar-nav";

const RULES = [
  ["Totals are exact", "Amounts are added in whole fils. Percentages such as VAT are rounded to the nearest fils."],
  ["Status travels with the number", "Each headline figure says whether it is matched, estimated or incomplete."],
  ["Inventory is not an expense", "Stock purchases are left out of operating expenses by default, so COGS is not counted twice."],
  // Planned behaviour. Do not state it as fact until the backend enforces file deletion.
  ["Planned: raw files", "Uploads are not available yet. We plan to use a statement file only to read its lines, then delete it. This is not in place today, so do not rely on it."],
  ["Planned: records from files", "We plan to keep the order, fee and payout lines read from a file as separate records, which stay after the file itself is gone."],
  ["Keep your tax records", "UAE rules generally require records to be kept for at least 5 years for VAT and 7 years for Corporate Tax, and longer in some cases, such as real estate. This app is not your archive: keep your original files, and check your case with a tax adviser."],
  ["Unknown lines are quarantined", "A statement line that is not recognised is held for review and never guessed into a total."],
];

export function PrivacyDialog() {
  return (
    <Dialog>
      <DialogTrigger className={navItemClass}>
        <ShieldCheck className="size-4" aria-hidden /> Privacy &amp; Data Rules
      </DialogTrigger>
      <DialogContent className="max-h-[85dvh] overflow-y-auto bg-card">
        <DialogHeader>
          <DialogTitle>Privacy &amp; Data Rules</DialogTitle>
          <DialogDescription>
            {isMockApi
              ? "This build has no server. Reports use sample data, and expenses you add are kept in this browser only."
              : "Expenses you add are stored on the server for your workspace."}
          </DialogDescription>
        </DialogHeader>
        <dl className="space-y-4 text-sm">
          {RULES.map(([title, body]) => (
            <div key={title}>
              <dt className="font-medium">{title}</dt>
              <dd className="mt-0.5 text-muted-foreground">{body}</dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}
