"use client";

import { Download } from "lucide-react";
import { useCallback, useId, useState } from "react";
import { Card } from "@/components/shared/card";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAsync } from "@/hooks/use-async";
import { ApiError, exportsApi, type UploadsApi } from "@/lib/api";
import { saveFile } from "@/lib/download";
import type { MarketplaceAccount, Upload } from "@/lib/types";
import { canReset, formatCount, formatMoment, REPORT } from "@/lib/uploads";

const WORD = "CLEAR";
const SELECT =
  "h-9 w-full rounded-md border border-input bg-card px-2.5 text-sm text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 sm:w-96";
const messageOf = (cause: unknown) => (cause instanceof Error ? cause.message : "Something went wrong.");
const plural = (count: number, word: string) => `${formatCount(count)} ${word}${count === 1 ? "" : "s"}`;
const isSaved = ({ state }: Upload) => state === "processed";
const titleOf = (upload: Upload) => (upload.report_type ? REPORT[upload.report_type].title : "Report not known");

interface StartOverProps {
  uploads: Upload[];
  accounts: MarketplaceAccount[];
  accountName: (id: string) => string;
  /** Clearing is for owners only. */
  canClear: boolean;
  client: UploadsApi;
  /** Afterwards, with what to tell the person. */
  onDone: (text: string) => void;
}

/** The two ways to undo what was saved, at the end of the page. */
export function StartOver({ uploads, accounts, accountName, canClear, client, onDone }: StartOverProps) {
  const id = useId();
  const [chosen, setChosen] = useState("");
  const [scope, setScope] = useState("");
  const [open, setOpen] = useState<"reset" | "clear" | null>(null);
  const options = uploads.filter(canReset);
  const upload = options.find((item) => item.id === chosen) ?? options[0];
  const nameOf = (item: Upload) => [
    titleOf(item), item.marketplace_account_id && accountName(item.marketplace_account_id), item.currency,
    formatMoment(item.created_at), isSaved(item) ? "saved" : "not saved yet",
  ].filter(Boolean).join(", ");
  const finish = (text: string) => {
    setOpen(null);
    onDone(text);
  };

  return (
    <Card aria-labelledby={`${id}-title`} className="space-y-5">
      <h2 id={`${id}-title`} className="font-semibold">Start over</h2>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-80">
          <Label htmlFor={`${id}-upload`}>Upload to reset</Label>
          <p id={`${id}-upload-hint`} className="mt-0.5 mb-2 max-w-prose text-xs text-muted-foreground">
            Takes one report out of every page, so that you can save it again without counting it twice.
          </p>
          {upload ? (
            <select
              id={`${id}-upload`} aria-describedby={`${id}-upload-hint`} className={SELECT} value={upload.id}
              onChange={(event) => setChosen(event.target.value)}
            >
              {options.map((item) => <option key={item.id} value={item.id}>{nameOf(item)}</option>)}
            </select>
          ) : <p className="text-sm text-muted-foreground">No upload has anything to reset.</p>}
        </div>
        <Button variant="outline" disabled={!upload} onClick={() => setOpen("reset")}>Reset saved state</Button>
      </div>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 border-t pt-5">
        <div className="min-w-0 flex-1 basis-80">
          <Label htmlFor={`${id}-scope`}>History to clear</Label>
          <p id={`${id}-scope-hint`} className="mt-0.5 mb-2 max-w-prose text-xs text-muted-foreground">
            {canClear
              ? "Deletes saved reports for good. Expenses, product costs and accounts stay."
              : "Only an owner of this workspace can delete saved reports."}
          </p>
          {canClear && (
            <select
              id={`${id}-scope`} aria-describedby={`${id}-scope-hint`} className={SELECT} value={scope}
              onChange={(event) => setScope(event.target.value)}
            >
              <option value="">Every account in this workspace</option>
              {accounts.map((account) => <option key={account.id} value={account.id}>{accountName(account.id)}</option>)}
            </select>
          )}
        </div>
        {canClear && <Button variant="destructive" onClick={() => setOpen("clear")}>Clear saved history</Button>}
      </div>
      {open === "reset" && upload && (
        <ResetDialog upload={upload} name={nameOf(upload)} client={client} onClose={() => setOpen(null)} onDone={finish} />
      )}
      {open === "clear" && (
        <ClearDialog
          accountId={scope || null} scope={scope ? accountName(scope) : "every account in this workspace"}
          client={client} onClose={() => setOpen(null)} onDone={finish}
        />
      )}
    </Card>
  );
}

interface DialogProps {
  client: UploadsApi;
  onClose: () => void;
  onDone: (text: string) => void;
}

function ResetDialog({ upload, name, client, onClose, onDone }: DialogProps & { upload: Upload; name: string }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const saved = isSaved(upload);

  async function reset() {
    setBusy(true);
    setProblem(null);
    try {
      await client.resetUpload(upload.id, saved);
      onDone(saved
        ? `${titleOf(upload)} was reset and counts nowhere. Choose its files again above to save it again.`
        : "The upload was reset to its files. Press Continue under Earlier uploads to read them again.");
    } catch (cause) {
      setProblem(messageOf(cause));
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{saved ? "Reset this saved report?" : "Reset this upload?"}</DialogTitle>
          <DialogDescription>{name}</DialogDescription>
        </DialogHeader>
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          {saved ? (
            <>
              <li>Its figures leave every page, also Payouts and Month check, until you save it again.</li>
              <li>You need its files again, because the app does not keep them.</li>
              <li>Decisions made by hand on its rows are not carried over. To keep them, upload the same file again without a reset.</li>
              <li>A report that it had replaced does not come back.</li>
            </>
          ) : (
            <>
              <li>The account, currency and columns that were chosen are forgotten.</li>
              <li>The files stay, and you can read them again until their 24 hours are over.</li>
              <li>Nothing of it was saved, so no figure changes.</li>
            </>
          )}
        </ul>
        {problem && <p role="alert" className="text-sm text-status-discrepancy-ink">{problem}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" disabled={busy} onClick={onClose}>Keep it</Button>
          <Button disabled={busy} className="hover:bg-primary-hover" onClick={() => void reset()}>
            {busy ? "Resetting…" : saved ? "Reset report" : "Reset upload"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ClearDialog({ accountId, scope, client, onClose, onDone }: DialogProps & { accountId: string | null; scope: string }) {
  const id = useId();
  const { data: found, error, loading, retry } = useAsync(useCallback(() => client.savedHistory(accountId), [client, accountId]));
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState<"clear" | "download" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const isReady = found !== null && !loading && !error && found.uploads > 0;

  async function clear(event: React.FormEvent) {
    event.preventDefault();
    if (!isReady || busy || typed.trim() !== WORD) return;
    setBusy("clear");
    setProblem(null);
    try {
      const gone = await client.clearHistory(accountId, found.uploads);
      onDone(`The saved history of ${scope} was cleared: ${plural(gone.saved_reports, "saved report")} deleted. You can upload the same files again.`);
    } catch (cause) {
      setProblem(messageOf(cause));
      setBusy(null);
      if (cause instanceof ApiError && cause.status === 409) {
        setTyped(""); // for the new numbers
        retry();
      }
    }
  }
  async function download() {
    setBusy("download");
    setProblem(null);
    try {
      saveFile(await exportsApi!.exportEverything(), "ledgerpulse-all-records.zip");
    } catch (cause) {
      setProblem(messageOf(cause));
    }
    setBusy(null);
  }

  return (
    <Dialog open onOpenChange={(open) => !open && busy !== "clear" && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Clear the saved history?</DialogTitle>
          <DialogDescription>For {scope}. This cannot be undone.</DialogDescription>
        </DialogHeader>
        <div aria-live="polite" className="text-sm">
          {error ? (
            <p>What would be deleted could not be loaded. {error}{" "}
              <button type="button" className="underline underline-offset-4" onClick={retry}>Try again</button></p>
          ) : !found || loading ? <p className="text-muted-foreground">Counting what would be deleted…</p>
            : found.uploads === 0 ? <p>There is no saved history here.</p> : (
              <ul className="list-disc space-y-1.5 pl-5">
                <li>
                  {plural(found.saved_reports, "saved report")} with all rows and figures
                  {found.uploads > found.saved_reports && `, and ${plural(found.uploads - found.saved_reports, "other entry").replace("entrys", "entries")} of the list`}
                </li>
                {found.decisions > 0 && <li>{plural(found.decisions, "decision")} made by hand on held rows</li>}
                {found.confirmed_payouts > 0 && <li>{plural(found.confirmed_payouts, "payout")} that you confirmed at the bank</li>}
              </ul>
            )}
        </div>
        <p className="text-sm text-muted-foreground">
          Expenses, product costs, accounts and uploads that are not saved yet stay. UAE rules generally require tax records
          for at least 5 years for VAT and 7 years for Corporate Tax, so keep a copy first.
        </p>
        {exportsApi && (
          <Button variant="outline" size="sm" className="justify-self-start" disabled={busy !== null} onClick={() => void download()}>
            <Download aria-hidden /> {busy === "download" ? "Preparing…" : "Download all records"}
          </Button>
        )}
        <form onSubmit={clear} noValidate className="space-y-4">
          <div>
            <Label htmlFor={`${id}-word`} className="mb-1.5">Type {WORD} to confirm</Label>
            <Input
              id={`${id}-word`} autoComplete="off" autoCapitalize="characters" spellCheck={false} value={typed}
              disabled={!isReady} onChange={(event) => setTyped(event.target.value)}
            />
          </div>
          {problem && <p role="alert" className="text-sm text-status-discrepancy-ink">{problem}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" disabled={busy === "clear"} onClick={onClose}>Keep the history</Button>
            <Button type="submit" variant="destructive" disabled={!isReady || busy !== null || typed.trim() !== WORD}>
              {busy === "clear" ? "Deleting…" : "Delete for good"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
