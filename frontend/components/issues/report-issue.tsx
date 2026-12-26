"use client";

import { CircleCheck, Flag, TriangleAlert } from "lucide-react";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { CopyButton } from "@/components/contact/copy-button";
import { useSession } from "@/components/session/session-provider";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { issuesApi } from "@/lib/api";
import { ISSUE_KINDS } from "@/lib/codes";
import { diagnostics, ISSUE_LABEL, issueText, prepared, type Issue, type IssueKind } from "@/lib/issues";

const field =
  "h-9 w-full rounded-md border border-input bg-card px-2.5 text-base shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 md:text-sm";

type State = "open" | "sending" | "sent" | { problem: string };

const newReport = (pathname: string): Issue => ({
  reference: crypto.randomUUID(), kind: "wrong_figure", message: "", wants_answer: false, ...diagnostics(pathname),
});

/** At the end of every page behind the sign-in. What was typed stays when the drawer is closed by accident. */
export function ReportIssue() {
  const session = useSession();
  const pathname = usePathname();
  const [issue, setIssue] = useState<Issue | null>(null);
  const [state, setState] = useState<State>("open");
  if (!session || !issuesApi) return null;
  const client = issuesApi;

  async function send() {
    if (!issue || state === "sending") return;
    setState("sending");
    try {
      await client.reportIssue(prepared(issue));
      setState("sent");
    } catch (cause) {
      setState({ problem: cause instanceof Error ? cause.message : "The report was not sent." });
    }
  }

  return (
    <Sheet
      onOpenChange={(open) => {
        if (!open) return;
        const isNew = !issue || state === "sent";
        setIssue(isNew ? newReport(pathname) : { ...issue, ...diagnostics(pathname) });
        if (isNew) setState("open");
      }}
    >
      <SheetTrigger asChild>
        <Button
          variant="outline" aria-label="Report an issue with this page"
          className="h-11 border-foreground/40 bg-card px-4 text-sm font-semibold text-foreground max-sm:w-full"
        >
          <Flag aria-hidden className="text-primary-ink" /> Report an issue
        </Button>
      </SheetTrigger>
      <SheetContent className="w-full overflow-y-auto bg-card p-5 sm:max-w-md">
        <div className="pr-8">
          <SheetTitle>Report an issue</SheetTitle>
          <SheetDescription className="mt-1">
            Tell us what went wrong here. No files, rows or figures from your account are attached.
          </SheetDescription>
        </div>
        {issue && (state === "sent"
          ? <Sent reference={issue.reference} wantsAnswer={issue.wants_answer} onAnother={() => { setIssue(newReport(pathname)); setState("open"); }} />
          : <IssueForm issue={issue} state={state} onChange={setIssue} onSend={send} />)}
      </SheetContent>
    </Sheet>
  );
}

function Sent({ reference, wantsAnswer, onAnother }: { reference: string; wantsAnswer: boolean; onAnother: () => void }) {
  const heading = useRef<HTMLParagraphElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  return (
    <div>
      <p ref={heading} tabIndex={-1} className="flex items-center gap-2 font-semibold outline-none">
        <CircleCheck className="size-5 text-status-matched" aria-hidden /> Your report was sent
      </p>
      <p className="mt-1.5 text-sm text-muted-foreground">
        Reference <span className="num text-foreground">{reference.slice(0, 8)}</span>.{" "}
        {wantsAnswer && "We answer to the email address you sign in with."}
      </p>
      <Button variant="outline" size="sm" className="mt-4" onClick={onAnother}>Report something else</Button>
    </div>
  );
}

interface IssueFormProps {
  issue: Issue;
  state: State;
  onChange: (issue: Issue) => void;
  onSend: () => void;
}

function IssueForm({ issue, state, onChange, onSend }: IssueFormProps) {
  const id = useId();
  const sent = prepared(issue);
  const alert = useRef<HTMLDivElement>(null);
  const problem = typeof state === "object" ? state.problem : null;
  // On a phone it would be below the edge of the screen.
  useEffect(() => { if (problem) alert.current?.scrollIntoView?.({ block: "end" }); }, [problem]);
  const wasRedacted = sent.message !== issue.message.replace(/\r\n?/g, "\n").trim();
  const facts = [
    ["Page", issue.page], ["Version", issue.build.slice(0, 7)], ["Window", issue.viewport.replace("x", " × ")],
    ["Time", `${issue.occurred_at.slice(0, 19).replace("T", " ")} UTC`],
  ];
  return (
    <form
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        onSend();
      }}
    >
      <div>
        <Label htmlFor={`${id}-kind`} className="mb-1.5">What is it about?</Label>
        <select
          id={`${id}-kind`} value={issue.kind} className={field}
          onChange={(event) => onChange({ ...issue, kind: event.target.value as IssueKind })}
        >
          {ISSUE_KINDS.map((kind) => <option key={kind} value={kind}>{ISSUE_LABEL[kind]}</option>)}
        </select>
      </div>
      <div>
        <Label htmlFor={`${id}-message`} className="mb-1.5">What happened, and what did you expect?</Label>
        <Textarea
          id={`${id}-message`} required maxLength={2000} rows={5} value={issue.message}
          aria-describedby={`${id}-hint`}
          onChange={(event) => onChange({ ...issue, message: event.target.value })}
        />
        <p id={`${id}-hint`} className="mt-1.5 text-xs text-muted-foreground">
          Please name no customers. Email addresses, links, long numbers and pasted table rows are taken out before sending.
        </p>
      </div>
      <div role="status" className="empty:hidden">
        {wasRedacted && (
          <div className="rounded-lg border bg-subtle/60 p-3 text-sm">
            <p className="font-medium">We take some of this out. This is what we receive:</p>
            <p className="mt-1.5 max-h-40 overflow-y-auto break-words whitespace-pre-wrap text-muted-foreground">{sent.message}</p>
          </div>
        )}
      </div>
      <div className="rounded-lg border p-3 text-sm">
        <p className="font-medium">Sent with your report</p>
        <dl className="mt-1.5 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-muted-foreground">
          {facts.map(([name, value]) => (
            <div key={name} className="contents"><dt>{name}</dt><dd className="num break-words text-foreground">{value}</dd></div>
          ))}
        </dl>
      </div>
      <label className="flex items-start gap-2.5 text-sm">
        <input
          type="checkbox" checked={issue.wants_answer}
          className="mt-0.5 size-4 shrink-0 accent-primary outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
          onChange={(event) => onChange({ ...issue, wants_answer: event.target.checked })}
        />
        <span>Add my sign-in email address, so that you can answer me</span>
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <TactileButton type="submit" aria-disabled={state === "sending"} className="hover:bg-primary-hover">
          {state === "sending" ? "Sending…" : "Send report"}
        </TactileButton>
        <CopyButton label="Copy report" text={() => issueText(issue)} />
      </div>
      <div ref={alert} role="alert" className="empty:hidden">
        {problem && (
          <p className="flex gap-2 text-sm text-status-discrepancy-ink">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span>{problem} What you typed is still here, and you can copy it.</span>
          </p>
        )}
      </div>
    </form>
  );
}
