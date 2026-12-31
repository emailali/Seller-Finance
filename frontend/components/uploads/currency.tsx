"use client";

import { useId, useState } from "react";
import { Card } from "@/components/shared/card";
import { CurrencySelect } from "@/components/shared/currency-select";
import { StatusBadge } from "@/components/shared/status-badge";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import type { CurrencyCode, CurrencyFound, Upload } from "@/lib/types";
import { ViewTitle } from "./view-title";

const and = new Intl.ListFormat("en", { type: "conjunction" });

const WHY: Record<CurrencyFound["found"], (codes: string) => string> = {
  missing: () => "The report does not name a currency, and the app does not assume one.",
  partly: (codes) => `Some of these files name ${codes}, and others name no currency.`,
  unclear: (codes) => `The files use a sign that can mean more than one currency${codes && `, such as ${codes}`}.`,
  mixed: (codes) => `The files name more than one currency: ${codes}. The app never adds them up. Rows in another one than you choose are held for review.`,
  not_possible: (codes) => `The files name ${codes}, which has three decimals. The app cannot keep such amounts exactly yet. Go on only if the files are wrong about it.`,
  clear: (codes) => `The files name ${codes}.`,
  no_amounts: () => "These files have no amounts.",
  unknown: () => "The app needs to know the currency of these files.",
};

/** The server did not find one clear currency, so nothing goes on before the person says it. */
export function CurrencyQuestion({ found, onChoose, onCancel }: {
  found: CurrencyFound | null; onChoose: (code: CurrencyCode) => void; onCancel: () => void;
}) {
  const id = useId();
  const [code, setCode] = useState<CurrencyCode | "">(found?.suggested ?? "");
  return (
    <Card className="max-w-2xl">
      <ViewTitle>Which currency are these files in?</ViewTitle>
      <p className="mt-1 max-w-prose text-sm">{WHY[found?.found ?? "unknown"](and.format(found?.codes ?? []))}</p>
      <FileNote note={found?.note ?? null} isUnread={found?.is_unread ?? false} />
      <form
        className="mt-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (code) onChoose(code);
        }}
      >
        <Label htmlFor={`${id}-code`} className="mb-1.5">Currency of every amount</Label>
        <CurrencySelect id={`${id}-code`} value={code} onValueChange={setCode} first={found?.codes} className="sm:w-80" />
        <p className="mt-1 text-xs text-muted-foreground">Amounts are kept as printed. Nothing is converted.</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <TactileButton type="submit" className="hover:bg-primary-hover" disabled={!code}>{code ? `Continue in ${code}` : "Continue"}</TactileButton>
          <Button variant="outline" onClick={onCancel}>Cancel this upload</Button>
        </div>
      </form>
    </Card>
  );
}

/** What the files say, word for word. An odd note is a hint and stops nothing. */
export function FileNote({ note, isUnread }: { note: string | null; isUnread: boolean }) {
  if (!note && !isUnread) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
      {isUnread && <StatusBadge status="estimated" label="Currency note not understood" />}
      {note && <p className="min-w-0 text-muted-foreground">The files say: <q className="wrap-anywhere text-foreground">{note}</q></p>}
    </div>
  );
}

interface ConfirmCurrencyProps {
  /** That this preview was read in. */
  read: CurrencyCode;
  upload: Upload;
  value: CurrencyCode;
  onChange: (code: CurrencyCode) => void;
  /** Reads the same files in the other one. Missing if this browser no longer has them. */
  onReadIn?: (code: CurrencyCode) => void;
  disabled: boolean;
}

/** Filled in with what the files say. Saving confirms it. */
export function ConfirmCurrency({ read, upload, value, onChange, onReadIn, disabled }: ConfirmCurrencyProps) {
  const id = useId();
  const { currency_found: named, currency_note: note, currency_note_is_unread: isUnread } = upload;
  return (
    <div className="mt-4 rounded-lg border bg-subtle/50 p-4">
      <Label htmlFor={`${id}-code`} className="mb-1.5">Currency of these files</Label>
      <CurrencySelect
        id={`${id}-code`} value={value} onValueChange={onChange} first={[read, ...(named ? [named] : [])]}
        disabled={disabled || !onReadIn} className="sm:w-80" aria-describedby={`${id}-why`}
      />
      <p id={`${id}-why`} className="mt-1.5 max-w-prose text-xs text-muted-foreground">
        {named === read ? `Found in the files. Saving confirms ${read}.`
          : named ? `The files name ${named}, and you chose ${read}.` : `You chose ${read}, because the files do not name one clearly.`}{" "}
        Nothing is converted.
        {!onReadIn && " You can still change it after saving."}
      </p>
      <FileNote note={note} isUnread={isUnread} />
      {value !== read && onReadIn && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button type="button" onClick={() => onReadIn(value)} className="hover:bg-primary-hover">Read the files in {value}</Button>
          <Button type="button" variant="outline" onClick={() => onChange(read)}>Keep {read}</Button>
        </div>
      )}
    </div>
  );
}

/** For a saved upload. It moves the report to the pages of the other currency, and changes no amount. */
export function ChangeCurrency({ upload, onChange }: {
  upload: Upload;
  /** Missing for someone who can only look, and for a cost list. */
  onChange?: (to: CurrencyCode, from: CurrencyCode) => Promise<void>;
}) {
  const id = useId();
  const { currency, currency_note: note, currency_note_is_unread: isUnread } = upload;
  const [code, setCode] = useState<CurrencyCode | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!currency) return null;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !code || code === currency || !onChange) return;
    setBusy(true);
    setError(null);
    try {
      await onChange(code, currency!);
      setCode(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card aria-labelledby={`${id}-title`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={`${id}-title`} className="font-semibold">Currency: <span className="num">{currency}</span></h3>
        {onChange && code === null && <Button variant="outline" size="sm" onClick={() => setCode(currency)}>Change currency</Button>}
      </div>
      <FileNote note={note} isUnread={isUnread} />
      {code !== null && (
        <form onSubmit={save} className="mt-3">
          <Label htmlFor={`${id}-code`} className="mb-1.5">Currency of this report</Label>
          <CurrencySelect id={`${id}-code`} value={code} onValueChange={setCode} first={[currency]} autoFocus className="sm:w-80" />
          <p className="mt-1.5 max-w-prose text-xs text-muted-foreground">
            The amounts stay as they are, and nothing is converted. The report leaves the {currency} pages and counts once, on
            those of the new currency. Decisions made by hand stay.
          </p>
          {error && <p role="alert" className="mt-2 text-sm text-status-discrepancy-ink">{error}</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            <Button type="submit" disabled={busy || code === currency} className="hover:bg-primary-hover">
              {busy ? "Saving…" : code === currency ? "Choose another one" : `Change to ${code}`}
            </Button>
            <Button type="button" variant="outline" disabled={busy} onClick={() => { setCode(null); setError(null); }}>Keep {currency}</Button>
          </div>
        </form>
      )}
    </Card>
  );
}
