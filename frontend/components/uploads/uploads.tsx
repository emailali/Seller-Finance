"use client";

import { ArrowLeft } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { useSession } from "@/components/session/session-provider";
import { Card } from "@/components/shared/card";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAsync } from "@/hooks/use-async";
import { ApiError, uploadsApi, type UploadsApi } from "@/lib/api";
import { MARKETPLACE_LABEL, type ConfirmChoices, type CurrencyCode, type ImportResult, type MarketplaceAccount, type ReportType, type Upload } from "@/lib/types";
import {
  failureLabel, hasEnded, rawFilesDeleted, readUpload, REPORT, type Choice, type Outcome, type Problems, type Step,
} from "@/lib/uploads";
import { AccountPicker } from "./account-picker";
import { CurrencyQuestion } from "./currency";
import { FilePicker, type ChosenFile } from "./file-picker";
import { ColumnMatcher } from "./column-matcher";
import { Folder, isReady, split, unusable, type Part, type PartOutcome } from "./folder";
import { Progress } from "./progress";
import { ReplaceQuestion } from "./questions";
import type { FileActions } from "./reading-report";
import { StartOver } from "./start-over";
import { UploadHistory } from "./upload-history";
import { PreviewView, ResultView } from "./upload-preview";
import { ViewTitle } from "./view-title";

type View =
  | { at: "start" }
  | { at: "working"; id: string | null; step: Step; detail: string | null }
  | Exclude<Outcome, { at: "preview" | "saved" }>
  /** `others` are reports in the same files that are not saved yet. */
  | (Extract<Outcome, { at: "saved" }> & { others: ReportType[]; problems: Problems })
  /** The key belongs to this preview, so every retry of Confirm sends the same one. */
  | (Extract<Outcome, { at: "preview" }> & { key: string; isSaving: boolean; error: string | null })
  /** Something went wrong on the way. The upload still waits on the server. */
  | { at: "stopped"; id: string | null; message: string }
  /** The list of all reports of one drop of files. */
  | { at: "folder" };

/** What the person said about the files on screen. */
type Wish = Omit<Choice, "accountId">;

interface UploadsProps {
  /** A saved upload to show on arrival. */
  openId?: string;
}

export function Uploads({ openId }: UploadsProps) {
  if (uploadsApi) return <LiveUploads client={uploadsApi} openId={openId} />;
  return (
    <Card className="max-w-2xl">
      <h2 className="font-semibold">Uploads need the real backend</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        This version runs on sample data in your browser. It has no server that could read a file, so nothing can be
        uploaded here.
      </p>
    </Card>
  );
}

const messageOf = (cause: unknown) => (cause instanceof Error ? cause.message : "Something went wrong.");
/** The key stays with the preview, whichever way it is confirmed. */
const keyed = (outcome: Outcome): PartOutcome => (outcome.at === "preview" ? { ...outcome, key: crypto.randomUUID() } : outcome);
function viewOf(outcome: PartOutcome): Extract<View, { at: "preview" | "saved" | "choose" | "ended" | "stopped" }> {
  if (outcome.at === "preview") return { ...outcome, key: outcome.key ?? crypto.randomUUID(), isSaving: false, error: null };
  if (outcome.at === "left_out") throw new Error("There is nothing to show.");
  if (outcome.at === "saved") return { ...outcome, others: [], problems: {} };
  return outcome;
}
/** Short enough for an idempotency key. */
async function digest(text: string): Promise<string> {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
/** Another choice is another request, so it needs a key of its own. */
async function keyFor(key: string, choices: ConfirmChoices): Promise<string> {
  const said = JSON.stringify(choices);
  return said === "{}" ? key : `${key}.${await digest(said)}`;
}
/** The server looked at this file and does not want it. Sending it again would not help. */
const isRefusal = (cause: unknown) => cause instanceof ApiError && [413, 415, 422].includes(cause.status);

function LiveUploads({ client, openId }: UploadsProps & { client: UploadsApi }) {
  const role = useSession()?.organization.role;
  const canEdit = role !== "viewer";
  const load = useCallback(
    async () => {
      const [list, accounts] = await Promise.all([client.listUploads(), client.listMarketplaceAccounts()]);
      return { ...list, accounts };
    },
    [client],
  );
  const { data, error: loadError, loading, retry: reload } = useAsync(load);

  const { showCurrency, forgetCurrency } = useFilters();
  const [view, setView] = useState<View>({ at: "start" });
  const [files, setFiles] = useState<ChosenFile[]>([]);
  const [chosenAccount, setAccount] = useState("");
  const [wish, setWish] = useState<Wish>({});
  const [notice, setNotice] = useState<{ text: string; isError: boolean } | null>(null);
  /** The names stay in this browser. The server knows a file by its content only. */
  const [names, setNames] = useState<ReadonlyMap<string, string>>(new Map());
  /** The upload that the chosen files are going into. */
  const target = useRef<string | null>(null);
  /** The files of the upload on screen, so that another report in them can follow. Gone with the page. */
  const [sentFiles, setSentFiles] = useState<ChosenFile[]>([]);
  /** Files that the server did not accept. The others went on without them. */
  const [notSent, setNotSent] = useState<FileActions["notSent"]>([]);
  /** Reports of those files that are saved. */
  const savedReports = useRef(new Set<ReportType>());
  /** What is running now. Answers to anything older are ignored. */
  const run = useRef(new AbortController());
  /** Each report of the files, if they hold more than one. */
  const [parts, setParts] = useState<Part[] | null>(null);
  const [badFiles, setBadFiles] = useState<{ name: string; reason: string }[]>([]);
  /** The one of them that is on screen by itself. */
  const openPart = useRef<string | null>(null);
  /** Goes on with the others while one is on screen. */
  const folderRun = useRef(new AbortController());
  /** Then the first heading takes the focus, because the button that had it is gone. */
  const [cameBack, setCameBack] = useState(false);
  useEffect(() => {
    if (openId) void read(openId, null, begin());
    return () => {
      run.current.abort();
      folderRun.current.abort();
    };
    // Only on arrival. The page starts afresh for another id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const accounts = data?.accounts ?? [];
  const accountId = chosenAccount || (accounts.length === 1 ? accounts[0].id : "");
  const accountName = (id: string) => {
    const account = accounts.find((item) => item.id === id);
    return account ? `${MARKETPLACE_LABEL[account.marketplace]}: ${account.display_name}` : "a marketplace account";
  };
  const fileNames = (upload: Upload) => (id: string) => {
    const index = upload.files.findIndex((file) => file.id === id);
    return names.get(upload.files[index]?.sha256) ?? `File ${index + 1}`;
  };

  function begin(): AbortSignal {
    run.current.abort();
    run.current = new AbortController();
    setNotice(null);
    return run.current.signal;
  }

  const patch = (key: string, more: Partial<Part>) =>
    setParts((current) => current && current.map((part) => (part.key === key ? { ...part, ...more } : part)));

  /** Shows what an upload came to, and keeps it for the list if it is one report of several. */
  function show(next: Extract<View, { at: "preview" | "saved" | "choose" | "ended" | "stopped" }>, more: Partial<Part> = {}) {
    setView(next);
    if (openPart.current) patch(openPart.current, { ...more, outcome: next });
  }

  function backToFolder(outcome?: PartOutcome) {
    begin();
    if (openPart.current && outcome) patch(openPart.current, { outcome });
    openPart.current = null;
    target.current = null;
    setView({ at: "folder" });
    reload();
  }

  const leave = () => (openPart.current ? backToFolder() : backToStart());

  function backToStart(next: typeof notice = null) {
    begin();
    folderRun.current.abort();
    openPart.current = null;
    setParts(null);
    setBadFiles([]);
    setNotice(next);
    setView({ at: "start" });
    setWish({});
    setSentFiles([]);
    setNotSent([]);
    savedReports.current.clear();
    setCameBack(true);
    reload();
  }

  /** The chosen files are on the server now, so the next upload starts empty. */
  function forgetFiles() {
    target.current = null;
    setFiles([]);
  }

  async function read(id: string, choice: Choice | null, signal: AbortSignal) {
    const onStep = (step: Step) => setView({ at: "working", id, step, detail: null });
    try {
      const outcome = await readUpload(client, id, choice, onStep, signal);
      if (signal.aborted) return;
      show(viewOf(outcome));
    } catch (cause) {
      if (!signal.aborted) show({ at: "stopped", id, message: messageOf(cause) });
    }
  }

  /** The first reading of these files. If they hold several reports, each gets an upload of its own from here on. */
  async function readAll(id: string, choice: Choice, chosen: ChosenFile[], signal: AbortSignal) {
    let list: Part[] = [];
    const nameOf = (upload: Upload, fileId: string) => {
      const sha = upload.files.find((file) => file.id === fileId)?.sha256;
      return chosen.find((file) => file.sha256 === sha)?.file.name ?? "A file";
    };
    const { accountId: account, ...wished } = choice;
    let first: PartOutcome;
    try {
      first = keyed(await readUpload(client, id, choice, (step) => {
        if (list.length > 0) patch(list[0].key, { step });
        else setView({ at: "working", id, step, detail: null });
      }, signal, (found) => {
        const made = list.length > 0 ? [] : split(found, chosen, wished);
        if (made.length < 2) return;
        list = made;
        // Opening one of them must not stop the others
        folderRun.current = run.current;
        run.current = new AbortController();
        setParts(made);
        setBadFiles(unusable(found, nameOf));
        setView({ at: "folder" });
      }));
    } catch (cause) {
      first = { at: "stopped", id, message: messageOf(cause) };
    }
    if (signal.aborted) return;
    if (list.length === 0) return show(viewOf(first));
    patch(list[0].key, { step: null, outcome: first });
    for (const part of list.slice(1)) {
      let own: string | null = null;
      try {
        patch(part.key, { step: "send" });
        own = (await client.startUpload()).id;
        for (const { file, type } of part.files) await client.addUploadFile(own, file, type, signal);
        const outcome = await readUpload(client, own, { accountId: account, ...part.wish }, (step) => patch(part.key, { step }), signal);
        if (signal.aborted) return;
        patch(part.key, { step: null, outcome: keyed(outcome) });
      } catch (cause) {
        if (signal.aborted) return;
        patch(part.key, { step: null, outcome: { at: "stopped", id: own, message: messageOf(cause) } });
      }
    }
  }

  function openReport(part: Part) {
    const { outcome } = part;
    if (!outcome || outcome.at === "left_out") return;
    openPart.current = part.key;
    setSentFiles(part.files);
    setNotSent([]);
    setWish(part.wish);
    if (outcome.at === "stopped") {
      const choice = { accountId, ...part.wish };
      if (outcome.id) void read(outcome.id, choice, begin());
      else void send(part.files, part.wish);
    } else setView(viewOf(outcome));
  }

  async function saveAll() {
    const { signal } = folderRun.current;
    let shown: CurrencyCode | null = null;
    for (const part of (parts ?? []).filter(isReady)) {
      if (part.outcome?.at !== "preview") continue;
      const { preview, key = part.key } = part.outcome;
      patch(part.key, { step: "save" });
      try {
        // The list names the currency of each, and the button says them again.
        const choices = preview.currency ? { currency: preview.currency } : {};
        const result = await client.confirmUpload(
          preview.upload.id, preview.preview_fingerprint!, await keyFor(key, choices), choices,
        );
        shown ??= result.upload.currency;
        patch(part.key, { step: null, outcome: { at: "saved", result } });
      } catch (cause) {
        // The preview stays, so that the report can be opened and saved by itself. Its key makes sure of one import.
        const message = `It was not saved. ${messageOf(cause)}`;
        patch(part.key, { step: null, outcome: { at: "stopped", id: preview.upload.id, message } });
      }
      if (signal.aborted) break;
    }
    if (shown) showCurrency(shown);
    reload();
  }

  /** One answer for every report of the drop that names no clear currency. */
  async function answerAll(asking: Part[], currency: CurrencyCode) {
    const { signal } = folderRun.current;
    for (const part of asking) {
      if (part.outcome?.at !== "choose") continue;
      const { id } = part.outcome;
      const next = { ...part.wish, currency };
      patch(part.key, { step: "identify", wish: next });
      try {
        const outcome = await readUpload(client, id, { accountId, ...next }, (step) => patch(part.key, { step }), signal);
        if (signal.aborted) return;
        patch(part.key, { step: null, outcome: keyed(outcome) });
      } catch (cause) {
        if (signal.aborted) return;
        patch(part.key, { step: null, outcome: { at: "stopped", id, message: messageOf(cause) } });
      }
    }
  }

  /** The page shows the upload as it is now, and the dashboard follows it. */
  async function changeCurrency(result: ImportResult, to: CurrencyCode, from: CurrencyCode) {
    const upload = await client.changeCurrency(result.upload.id, to, from);
    const changed = { ...result, upload };
    setView((current) => (current.at === "saved" && current.result.upload.id === upload.id ? { ...current, result: changed } : current));
    if (openPart.current) patch(openPart.current, { outcome: { at: "saved", result: changed } });
    showCurrency(to);
  }

  /** Goes on with what the person said, from wherever the upload is. */
  function goOn(id: string, next: Wish, account = accountId) {
    setWish(next);
    void read(id, account ? { accountId: account, ...next } : null, begin());
  }

  async function send(chosen: ChosenFile[], next: Wish, left: typeof notSent = []) {
    if (!accountId) return setNotice({ text: "Choose the marketplace account first.", isError: true });
    if (chosen.length === 0) return setNotice({ text: "Choose at least one file.", isError: true });
    const signal = begin();
    setWish(next);
    const problems = new Map<string, string>();
    const sent = new Map(chosen.flatMap((file) => (file.isSent && file.sha256 ? [[file.key, file.sha256]] : [])));
    const progress = (index: number) => setView({
      at: "working", id: target.current, step: "send", detail: `File ${index + 1} of ${chosen.length}`,
    });
    let failure: string | null = null;
    progress(0);
    try {
      target.current ??= (await client.startUpload()).id;
      for (const [index, item] of chosen.entries()) {
        signal.throwIfAborted();
        if (sent.has(item.key)) continue;
        progress(index);
        try {
          const { sha256 } = await client.addUploadFile(target.current, item.file, item.type, signal);
          sent.set(item.key, sha256);
          setNames((known) => new Map(known).set(sha256, item.file.name));
        } catch (cause) {
          if (!isRefusal(cause)) throw cause;
          problems.set(item.key, messageOf(cause));
        }
      }
    } catch (cause) {
      if (signal.aborted) return;
      failure = messageOf(cause);
      // It may have been ended in another tab, or after 24 hours. The next try then starts a new one.
      if (cause instanceof ApiError && (cause.status === 404 || cause.status === 409)) {
        target.current = null;
        sent.clear();
      }
    }
    if (signal.aborted) return;
    if (failure || sent.size === 0) {
      setFiles(chosen.map((item) => ({
        ...item, isSent: sent.has(item.key), sha256: sent.get(item.key) ?? null, error: problems.get(item.key) ?? null,
      })));
      setNotice({ text: failure ?? "None of these files can be used. The reasons are below.", isError: true });
      setView({ at: "start" });
      return;
    }
    const id = target.current!;
    forgetFiles();
    setSentFiles(chosen.flatMap((item) => {
      const sha256 = sent.get(item.key);
      return sha256 ? [{ ...item, isSent: false, sha256 }] : [];
    }));
    setNotSent([...left, ...chosen.flatMap((item) => {
      const reason = problems.get(item.key);
      return reason ? [{ name: item.file.name, reason }] : [];
    })]);
    const isWhole = !openPart.current && !next.report && !next.sheets;
    if (!isWhole) return read(id, { accountId, ...next }, signal);
    await readAll(id, { accountId, ...next }, chosen.flatMap((item) => {
      const sha256 = sent.get(item.key);
      return sha256 ? [{ ...item, sha256 }] : [];
    }), signal);
  }

  /** What was settled about an upload stays settled, so a different reading needs a new one with the same files. */
  function readAgain(old: Upload, next: Wish) {
    void client.cancelUpload(old.id).catch(() => {}); // else it ends by itself after 24 hours
    void send(sentFiles, next, notSent);
  }

  /** One file in an upload of its own. The upload on screen waits in the list, unless it had only this file. */
  function readAlone(from: Upload, fileId: string, next: Wish) {
    const sha = from.files.find((file) => file.id === fileId)?.sha256;
    const file = sentFiles.find((item) => item.sha256 === sha);
    if (!file) return;
    if (from.files.length === 1 && !hasEnded(from)) void client.cancelUpload(from.id).catch(() => {});
    void send([file], next);
  }

  function actionsFor(upload: Upload, problems: Problems): FileActions {
    const isSaved = hasEnded(upload);
    return {
      notSent, reasons: problems, canRead: canEdit && sentFiles.length > 0,
      onMatch: (id) => readAlone(upload, id, {}),
      onReadAlone: (id) => readAlone(upload, id, {}),
      // Once the others are saved, reading them again as well would replace them too.
      onReplace: (id) => (isSaved ? readAlone(upload, id, { replace: true }) : readAgain(upload, { ...wish, replace: true })),
      ...(!isSaved && { onDates: (monthFirst: boolean) => readAgain(upload, { ...wish, monthFirst }) }),
    };
  }

  async function cancel(id: string | null) {
    begin();
    if (id === target.current) forgetFiles();
    if (id === null) return openPart.current ? backToFolder() : backToStart();
    try {
      const ended = await client.cancelUpload(id);
      if (openPart.current) return backToFolder({ at: "left_out" });
      const deleted = rawFilesDeleted(ended);
      backToStart({
        text: `The upload was cancelled and nothing was saved. ${
          ended.files.length === 0 ? "" : deleted ? "Its raw files were deleted." : "Its raw files are not deleted yet. The app keeps trying."
        }`.trim(),
        isError: false,
      });
    } catch (cause) {
      backToStart({ text: `The upload could not be cancelled. ${messageOf(cause)}`, isError: true });
    }
  }

  function remove(key: string) {
    setFiles((current) => current.filter((item) => item.key !== key).map((item) => ({ ...item, isSent: false })));
    setNotice(null);
    // A file cannot be taken out of an upload, so the rest goes into a new one.
    const old = target.current;
    target.current = null;
    if (old) void client.cancelUpload(old).then(reload, reload);
  }

  async function confirm(shown: Extract<View, { at: "preview" }>, choices: ConfirmChoices) {
    if (shown.isSaving || !shown.preview.preview_fingerprint) return;
    const { signal } = run.current;
    setView({ ...shown, isSaving: true, error: null });
    try {
      const { upload, preview_fingerprint: print } = shown.preview;
      const result = await client.confirmUpload(upload.id, print, await keyFor(shown.key, choices), choices);
      if (result.upload.currency) showCurrency(result.upload.currency);
      if (signal.aborted) return;
      savedReports.current.add(result.report_type);
      const others = new Set(shown.preview.unused_sheets.flatMap(({ report_type: kind }) =>
        kind && kind !== "unknown" && !savedReports.current.has(kind) ? [kind] : []));
      if (openPart.current) return backToFolder({ at: "saved", result });
      setView({ at: "saved", result, others: sentFiles.length > 0 ? [...others] : [], problems: shown.problems });
    } catch (cause) {
      if (!signal.aborted) {
        const lost = cause instanceof ApiError && cause.status === 0;
        const error = lost
          ? "The server did not answer, so it may have been saved or not. Press the button again: nothing is saved twice."
          : messageOf(cause);
        setView({ ...shown, isSaving: false, error });
      }
    }
  }

  async function addAccount(marketplace: MarketplaceAccount["marketplace"], name: string) {
    const added = await client.addMarketplaceAccount(marketplace, name);
    setAccount(added.id);
    reload();
  }

  if (!data)
    return loadError ? (
      <Card role="alert" className="max-w-2xl">
        <h2 className="font-semibold">The uploads could not be loaded</h2>
        <p className="mt-1 text-sm text-muted-foreground">{loadError}</p>
        <Button variant="outline" className="mt-4" onClick={reload}>Try again</Button>
      </Card>
    ) : (
      <div aria-busy>
        <span className="sr-only">Loading uploads</span>
        <div aria-hidden className="h-72 animate-pulse rounded-xl border bg-card motion-reduce:animate-none" />
      </div>
    );

  const picker = (
    <AccountPicker accounts={accounts} value={accountId} onChange={setAccount} onAdd={addAccount} />
  );

  const back = parts && view.at !== "folder" && view.at !== "start" && (
    <Button variant="ghost" size="sm" className="mb-3 -ml-2" onClick={() => backToFolder()}>
      <ArrowLeft aria-hidden /> All reports in these files
    </Button>
  );
  return <>{back}{content(data)}</>;

  function content({ limits, uploads }: NonNullable<typeof data>) {
    switch (view.at) {
      case "folder":
        return (
          <Folder
            parts={parts ?? []} account={accountName(accountId)} canSave={canEdit} notSent={notSent} leftOut={badFiles}
            onOpen={openReport} onSaveAll={() => void saveAll()}
            onCurrency={(asking, currency) => void answerAll(asking, currency)} onDone={() => backToStart()}
          />
        );

      case "working":
        return <Progress step={view.step} detail={view.detail} onCancel={() => void cancel(view.id)} />;

      case "preview":
        return (
          <PreviewView
            preview={view.preview} account={accountName(view.preview.marketplace_account_id)}
            fileName={fileNames(view.preview.upload)} isSaving={view.isSaving} error={view.error}
            onConfirm={(choices) => void confirm(view, choices)} onCancel={() => void cancel(view.preview.upload.id)}
            onPeriod={(period) => goOn(view.preview.upload.id, { ...wish, period }, view.preview.marketplace_account_id)}
            actions={actionsFor(view.preview.upload, view.problems)}
            onReadSheet={sentFiles.length === 0 ? undefined : ({ file_id: id, sheet_number: sheetNumber, report_type: kind }) => {
              const sha256 = view.preview.upload.files.find((file) => file.id === id)?.sha256;
              if (sha256) readAlone(view.preview.upload, id, {
                sheets: [{ sha256, sheetNumber }], ...(kind && kind !== "unknown" && { report: kind }),
              });
            }}
            onReadIn={sentFiles.length === 0 ? undefined : (currency) => readAgain(view.preview.upload, { ...wish, currency })}
            onUpload={() => (openPart.current ? backToFolder() : backToStart({
              text: "The preview is not saved yet. It waits for you under Earlier uploads, for up to 24 hours.", isError: false,
            }))}
          />
        );

      case "saved":
        return (
          <ResultView
            result={view.result} client={client} canEdit={canEdit}
            account={accountName(view.result.marketplace_account_id)}
            fileName={fileNames(view.result.upload)} others={view.others}
            onRead={(kind) => void send(sentFiles, { report: kind })} // a currency was said for one report, not for the next
            onCurrency={!canEdit || view.result.report_type === "product_costs" ? undefined : (to, from) => changeCurrency(view.result, to, from)}
            actions={actionsFor(view.result.upload, view.problems)} onUpload={leave} onDone={leave}
          />
        );

      case "ended":
        return <Ended upload={view.upload} problems={view.problems} fileName={fileNames(view.upload)} onDone={leave} />;

      case "stopped":
        return (
          <Card className="max-w-2xl">
            <ViewTitle>The upload stopped on the way</ViewTitle>
            <p role="alert" className="mt-1 text-sm">{view.message}</p>
            <p className="mt-1 text-sm text-muted-foreground">Nothing was saved without your confirmation. You can go on from here.</p>
            <div className="mt-4 flex flex-wrap gap-2">
              <TactileButton
                className="hover:bg-primary-hover"
                onClick={() => (view.id ? goOn(view.id, wish) : void send(sentFiles, wish))}
              >
                Try again
              </TactileButton>
              <Button variant="outline" onClick={() => void cancel(view.id)}>Cancel this upload</Button>
              <Button variant="ghost" onClick={() => backToStart()}>Back to uploads</Button>
            </div>
          </Card>
        );

      case "choose": {
        const onCancel = () => void cancel(view.id);
        const marketplace = accounts.find(({ id }) => id === accountId)?.marketplace;
        const options = (Object.keys(REPORT) as ReportType[])
          .filter((kind) => kind !== "unknown" && [marketplace, null].includes(REPORT[kind].marketplace));
        // A report of the other marketplace is no choice for this account.
        const chosen = wish.report && options.includes(wish.report) ? wish.report : undefined;
        const { found } = view;
        if (found?.needs === "currency")
          return (
            <CurrencyQuestion
              found={found.currency_found} onCancel={onCancel}
              onChoose={(currency) => goOn(view.id, { ...wish, currency })}
            />
          );
        if (found?.needs === "replace")
          return (
            <ReplaceQuestion
              found={found} fileName={fileNames(found.upload)} onCancel={onCancel}
              onReplace={() => goOn(view.id, { ...wish, replace: true })}
            />
          );
        if (found?.needs === "columns")
          return (
            <Card className="max-w-3xl">
              <ViewTitle>Which column is which?</ViewTitle>
              <p className="mt-1 max-w-prose text-sm text-muted-foreground">
                The app does not know this layout yet. Check its suggestions once, and it reads the next file like this by
                itself. For {accountName(found.marketplace_account_id)}. Nothing is saved before you confirm a preview.
              </p>
              <ColumnMatcher
                found={found} fileName={fileNames(found.upload)} reports={options} wished={wish.sheets ?? []} onCancel={onCancel}
                onMatch={(report, sheets) => goOn(view.id, { ...wish, report, sheets })}
              />
            </Card>
          );
        return (
          <Card className="max-w-2xl">
            <ViewTitle>{view.message ? "One question about these files" : "Which account are these files from?"}</ViewTitle>
            {view.message && <p role="alert" className="mt-1 text-sm">{view.message}</p>}
            <div className="mt-4 space-y-4">
              {picker}
              {view.message && (
                <div>
                  <Label htmlFor="report-type" className="mb-1.5">Report to save</Label>
                  <Select value={chosen ?? ""} onValueChange={(kind) => {
                    // Columns that were matched belong to the report before.
                    setWish((current) => ({ ...current, sheets: undefined, report: kind as ReportType }));
                  }}>
                    <SelectTrigger id="report-type" className="w-full sm:w-80">
                      <SelectValue placeholder="The one in the files" />
                    </SelectTrigger>
                    <SelectContent>
                      {options.map((kind) => <SelectItem key={kind} value={kind}>{REPORT[kind].title}</SelectItem>)}
                    </SelectContent>
                  </Select>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Needed only if the files hold more than one.
                  </p>
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <TactileButton
                  className="hover:bg-primary-hover" disabled={!accountId}
                  onClick={() => goOn(view.id, { ...wish, report: chosen, sheets: chosen && wish.sheets })}
                >
                  Continue
                </TactileButton>
                <Button variant="outline" onClick={onCancel}>Cancel this upload</Button>
              </div>
            </div>
          </Card>
        );
      }

      case "start":
        return (
          <div className="space-y-4">
            {notice && (
              <p
                role={notice.isError ? "alert" : "status"}
                className={
                  notice.isError
                    ? "rounded-lg border border-status-discrepancy/40 bg-status-discrepancy/10 px-4 py-3 text-sm text-status-discrepancy-ink"
                    : "rounded-lg border bg-card px-4 py-3 text-sm"
                }
              >
                {notice.text}
              </p>
            )}
            {loadError && (
              <p role="alert" className="text-sm text-status-discrepancy-ink">
                The list below may be out of date. {loadError}{" "}
                <button type="button" className="underline underline-offset-4" onClick={reload}>Try again</button>
              </p>
            )}
            {canEdit ? (
              <Card aria-labelledby="new-upload-title">
                {cameBack
                  ? <ViewTitle id="new-upload-title">Upload a report</ViewTitle>
                  : <h2 id="new-upload-title" className="text-base font-semibold">Upload a report</h2>}
                <p className="mt-1 mb-4 max-w-prose text-sm text-muted-foreground">
                  You see what was understood and what is held for review before anything is saved. The file name stays in
                  your browser.
                </p>
                <div className="space-y-4">
                  {picker}
                  {accounts.length > 0 && (
                    <>
                      <FilePicker
                        files={files} limits={limits} onRemove={remove}
                        onAdd={(added) => {
                          setNotice(null);
                          setFiles((current) => [...current, ...added]);
                        }}
                      />
                      <TactileButton className="hover:bg-primary-hover" onClick={() => void send(files, wish)}>
                        Read the files
                      </TactileButton>
                    </>
                  )}
                </div>
              </Card>
            ) : (
              <p className="text-sm text-muted-foreground">You can see uploads here. An owner or accountant can add them.</p>
            )}
            <div aria-busy={loading}>
              <UploadHistory
                uploads={uploads} canEdit={canEdit}
                onContinue={(upload) => void read(upload.id, accounts.length === 1 ? { accountId } : null, begin())}
                onCancel={(upload) => void cancel(upload.id)}
                onShow={(upload) => void read(upload.id, null, begin())}
              />
            </div>
            <p className="text-xs text-muted-foreground">
              To rebuild a saved report, upload the same file again. Decisions made by hand
              are kept, and you see every difference before it is saved.
            </p>
            {canEdit && (
              <StartOver
                uploads={uploads} accounts={accounts} accountName={accountName} canClear={role === "owner"} client={client}
                onDone={(text) => {
                  forgetCurrency();
                  backToStart({ text, isError: false });
                }}
              />
            )}
          </div>
        );
    }
  }
}

interface EndedProps {
  upload: Upload;
  problems: Problems;
  fileName: (id: string) => string;
  onDone: () => void;
}

/** One bad file ends an upload, so this says which one, why, and what became of the others. */
function Ended({ upload, problems, fileName, onDone }: EndedProps) {
  const others = upload.files.filter((file) => !(file.id in problems));
  const refused = Object.entries(problems);
  return (
    <Card className="max-w-2xl">
      <ViewTitle>
        {upload.state === "failed" ? "This upload was refused" : upload.state === "expired" ? "This upload has expired" : upload.state === "reset" ? "This report was reset" : "This upload was cancelled"}
      </ViewTitle>
      <div role="alert" className="mt-2 text-sm">
        {refused.length > 0 ? (
          <ul className="space-y-1">
            {refused.map(([id, detail]) => (
              <li key={id} className="wrap-anywhere"><span className="font-medium">{fileName(id)}:</span> {detail}</li>
            ))}
          </ul>
        ) : (
          upload.state === "failed" && <p>The reason: {failureLabel(upload.failure_code)}.</p>
        )}
      </div>
      <p className="mt-2 text-sm text-muted-foreground">
        {upload.state === "reset" ? "It counts nowhere. Upload its files again to save it again." : "Nothing was saved."} {rawFilesDeleted(upload) ? "The raw files were deleted." : "The raw files are not deleted yet. The app keeps trying."}
        {refused.length > 0 && others.length > 0 && ` Please upload the other ${others.length === 1 ? "file" : `${others.length} files`} again without this one.`}
      </p>
      <TactileButton className="mt-4 hover:bg-primary-hover" onClick={onDone}>Back to uploads</TactileButton>
    </Card>
  );
}
