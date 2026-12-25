"use client";

import { CircleCheck, Mail, TriangleAlert } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { LEAD_MARKETPLACES, LEAD_REGIONS } from "@/lib/codes";
import { leadText, mailto, sendLead, type Lead } from "@/lib/leads";
import { CONTACT_EMAIL } from "@/lib/site";
import { cn } from "@/lib/utils";
import { CopyButton } from "./copy-button";

const field =
  "h-9 w-full rounded-md border border-input bg-card px-2.5 text-base shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 md:text-sm";

interface LeadFormProps {
  /** Which part of the site this is, such as "welcome". */
  source: string;
  /** What the message starts with. The person can change it. */
  notes?: string;
  submitLabel: string;
  className?: string;
}

export function LeadForm({ source, notes = "", submitLabel, className }: LeadFormProps) {
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  const thanks = useRef<HTMLParagraphElement>(null);
  const [state, setState] = useState<"open" | "sending" | { sentTo: string } | { problem: string }>("open");
  const sentTo = typeof state === "object" && "sentTo" in state ? state.sentTo : null;
  const problem = typeof state === "object" && "problem" in state ? state.problem : null;
  useEffect(() => { if (sentTo) thanks.current?.focus(); }, [sentTo]);

  function read(): Lead {
    const data = new FormData(form.current ?? undefined);
    const text = (name: string) => String(data.get(name) ?? "").trim();
    return {
      name: text("name"), email: text("email"), region: (text("region") || LEAD_REGIONS[0]) as Lead["region"],
      marketplace: (text("marketplace") || null) as Lead["marketplace"], notes: text("notes"), source,
      website: text("website"),
    };
  }
  async function send() {
    if (state === "sending") return;
    const lead = read();
    setState("sending");
    try {
      await sendLead(lead);
      setState({ sentTo: lead.email });
    } catch (cause) {
      setState({ problem: cause instanceof Error ? cause.message : "The message was not sent." });
    }
  }

  if (sentTo)
    return (
      <div className={className}>
        <p ref={thanks} tabIndex={-1} className="flex items-center gap-2 font-semibold outline-none">
          <CircleCheck className="size-5 text-status-matched" aria-hidden /> Your message was sent
        </p>
        <p className="mt-1.5 text-sm text-muted-foreground">
          We answer by email to <span className="break-all text-foreground">{sentTo}</span>.
        </p>
        <Button variant="outline" size="sm" className="mt-4" onClick={() => setState("open")}>Write another message</Button>
      </div>
    );

  return (
    <form
      ref={form} method="post" className={cn("grid grid-cols-1 gap-4 sm:grid-cols-2", className)}
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <div>
        <Label htmlFor={`${id}-email`} className="mb-1.5">Email</Label>
        <Input id={`${id}-email`} name="email" type="email" autoComplete="email" required maxLength={254} />
      </div>
      <div>
        <Label htmlFor={`${id}-name`} className="mb-1.5">Name</Label>
        <Input id={`${id}-name`} name="name" autoComplete="name" required maxLength={100} />
      </div>
      <div>
        <Label htmlFor={`${id}-region`} className="mb-1.5">Region</Label>
        <select id={`${id}-region`} name="region" required defaultValue="" className={field}>
          <option value="" disabled>Choose one</option>
          {LEAD_REGIONS.map((region) => <option key={region}>{region}</option>)}
        </select>
      </div>
      <div>
        <Label htmlFor={`${id}-marketplace`} className="mb-1.5">
          Where you sell <span className="font-normal text-muted-foreground">(optional)</span>
        </Label>
        <select id={`${id}-marketplace`} name="marketplace" defaultValue="" className={field}>
          <option value="">Not stated</option>
          {LEAD_MARKETPLACES.map((marketplace) => <option key={marketplace}>{marketplace}</option>)}
        </select>
      </div>
      <div className="sm:col-span-2">
        <Label htmlFor={`${id}-notes`} className="mb-1.5">
          Message <span className="font-normal text-muted-foreground">(optional)</span>
        </Label>
        <Textarea id={`${id}-notes`} name="notes" key={notes} defaultValue={notes} maxLength={2000} rows={4} />
      </div>
      {/* For programs that fill in every field. People and screen readers never meet it. */}
      <div aria-hidden className="absolute -left-[9999px]">
        <label>Website <input name="website" tabIndex={-1} autoComplete="off" /></label>
      </div>

      <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
        <TactileButton type="submit" aria-disabled={state === "sending"} className="hover:bg-primary-hover">
          {state === "sending" ? "Sending…" : submitLabel}
        </TactileButton>
        <CopyButton label="Copy message" text={() => leadText(read())} />
        {CONTACT_EMAIL && (
          <Button
            type="button" variant="outline" size="sm"
            onClick={() => { window.location.href = mailto(CONTACT_EMAIL!, leadText(read())); }}
          >
            <Mail aria-hidden /> Open in your mail app
          </Button>
        )}
      </div>
      <div role="alert" className="empty:hidden sm:col-span-2">
        {problem && (
          <p className="flex gap-2 text-sm text-status-discrepancy-ink">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span>{problem} What you typed is still here, and you can copy it.</span>
          </p>
        )}
      </div>
      <p className="text-xs text-muted-foreground sm:col-span-2">
        We use these details only to answer you. Please send no statements, passwords or customer names here.
      </p>
    </form>
  );
}
