"use client";

import { ChevronRight, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { BrandMark } from "@/components/shared/brand-mark";
import { Card } from "@/components/shared/card";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { BRAND } from "@/lib/navigation";
import { HOME, SITE_URL } from "@/lib/site";
import type { Organization } from "@/lib/types";

export const ROLE_LABEL: Record<Organization["role"], string> = {
  owner: "Owner", accountant: "Accountant", viewer: "Viewer, read only",
};

export function Screen({ title, text, children }: { title: string; text: string; children: React.ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-5 flex items-center justify-center gap-2.5">
          <BrandMark />
          <p className="font-semibold">{BRAND}</p>
        </div>
        <Card className="p-6">
          <h1 className="text-lg font-semibold tracking-tight">{title}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{text}</p>
          {children}
        </Card>
      </div>
    </main>
  );
}

/** Runs one action at a time and keeps the reason if it fails. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

/** Always in the page, so that a screen reader announces the text when it appears. */
export function Problem({ text }: { text: string | null }) {
  return (
    <div role="alert" className="mt-4 empty:hidden">
      {text && (
        <p className="flex gap-2 text-sm text-status-discrepancy-ink">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>{text}</span>
        </p>
      )}
    </div>
  );
}

interface SignInProps {
  /** True when a session ended while someone was working. */
  ended: boolean;
  onSignIn: (email: string, password: string) => Promise<void>;
  onForgot: (email: string) => Promise<void>;
}

export function SignIn({ ended, onSignIn, onForgot }: SignInProps) {
  const [forgot, setForgot] = useState(false);
  const id = useId();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  if (forgot)
    return (
      <Screen title="Set a new password" text="We email you a link to choose one. Your old password works until then.">
        <LinkForm email={email} onSend={onForgot} />
        <Button variant="link" className="mt-4 px-0 text-muted-foreground underline" onClick={() => setForgot(false)}>
          Back to sign in
        </Button>
      </Screen>
    );
  return (
    <Screen
      title={ended ? "Please sign in again" : "Sign in"}
      text={ended ? "Your session has ended. An expense you were typing is kept. Other changes that were not saved are lost." : "Accounts are by invitation only."}
    >
      <form
        method="post"
        className="mt-5 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            try {
              await onSignIn(email, password);
            } finally {
              setPassword("");
            }
          });
        }}
      >
        <div>
          <Label htmlFor={`${id}-email`} className="mb-1.5">Email</Label>
          <Input
            id={`${id}-email`} name="email" type="email" autoComplete="username" required autoFocus
            value={email} onChange={(event) => setEmail(event.target.value)}
          />
        </div>
        <div>
          <Label htmlFor={`${id}-password`} className="mb-1.5">Password</Label>
          <Input
            id={`${id}-password`} name="password" type="password" autoComplete="current-password" required
            value={password} onChange={(event) => setPassword(event.target.value)}
          />
          {/* After the field, so that Tab goes from the email to the password. */}
          <Button
            type="button" variant="link" className="mt-1 h-auto min-h-6 p-0 text-sm font-normal text-primary-ink underline"
            onClick={() => setForgot(true)}
          >
            Forgot your password?
          </Button>
        </div>
        <TactileButton type="submit" aria-disabled={busy} className="w-full hover:bg-primary-hover">
          {busy ? "Signing in…" : "Sign in"}
        </TactileButton>
      </form>
      <Problem text={error} />
      <p className="mt-5 border-t pt-4 text-sm text-muted-foreground">
        New here?{" "}
        <Link href={`${SITE_URL}${HOME}`} className="font-medium text-primary-ink underline underline-offset-4">
          See what it does and ask for an invitation
        </Link>
      </p>
    </Screen>
  );
}

/** Asks for a link by email. It never says whether the address has an account. */
export function LinkForm({ email: typed = "", onSend }: { email?: string; onSend: (email: string) => Promise<void> }) {
  const id = useId();
  const [email, setEmail] = useState(typed);
  const [requested, setRequested] = useState(false);
  const done = useRef<HTMLParagraphElement>(null);
  const { busy, error, run } = useAction();
  useEffect(() => { if (requested) done.current?.focus(); }, [requested]);

  if (requested)
    return (
      <p ref={done} tabIndex={-1} className="mt-5 text-sm outline-none">
        If <span className="font-medium break-all">{email}</span> has an account, a link is on its way. It works once, usually
        for one hour. Nothing there after a few minutes? Look in your spam folder.
      </p>
    );
  return (
    <form
      method="post" className="mt-5 space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          await onSend(email);
          setRequested(true);
        });
      }}
    >
      <div>
        <Label htmlFor={`${id}-email`} className="mb-1.5">Email</Label>
        <Input
          id={`${id}-email`} name="email" type="email" autoComplete="username" required autoFocus
          value={email} onChange={(event) => setEmail(event.target.value)}
        />
      </div>
      <TactileButton type="submit" aria-disabled={busy} className="w-full hover:bg-primary-hover">
        {busy ? "Asking…" : "Email me a link"}
      </TactileButton>
      <Problem text={error} />
    </form>
  );
}

interface ChooseOrganizationProps {
  organizations: Organization[];
  onChoose: (id: string) => Promise<void>;
  onSignOut: () => Promise<void>;
}

export function ChooseOrganization({ organizations, onChoose, onSignOut }: ChooseOrganizationProps) {
  const { busy, error, run } = useAction();
  return (
    <Screen title="Choose a workspace" text="You can switch later from the account menu.">
      <ul className="mt-5 space-y-2">
        {organizations.map(({ id, name, role }) => (
          <li key={id}>
            <button
              type="button" aria-disabled={busy} onClick={() => void run(() => onChoose(id))}
              className="flex w-full items-center gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors hover:bg-subtle"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{name}</span>
                <span className="block text-xs text-muted-foreground">{ROLE_LABEL[role]}</span>
              </span>
              <ChevronRight className="size-4 text-muted-foreground" aria-hidden />
            </button>
          </li>
        ))}
      </ul>
      <Problem text={error} />
      <Button variant="link" className="mt-4 px-0 text-muted-foreground underline" onClick={() => void run(onSignOut)}>
        Sign out
      </Button>
    </Screen>
  );
}

interface NoOrganizationProps {
  /** Looks again whether someone added this person. This screen goes away if so. */
  onCheck: () => Promise<void>;
  onRequest: (name: string) => Promise<void>;
  onSignOut: () => Promise<void>;
}

/** Workspaces are set up by hand, so this offers both ways into one and creates none. */
export function NoOrganization({ onCheck, onRequest, onSignOut }: NoOrganizationProps) {
  const id = useId();
  const [name, setName] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const [requested, setRequested] = useState(false);
  const check = useAction();
  const request = useAction();
  const leave = useAction();
  return (
    <Screen title="You are signed in, but not in a workspace yet" text="There are two ways into one.">
      <section aria-labelledby={`${id}-join`} className="mt-5">
        <h2 id={`${id}-join`} className="text-sm font-medium">Joining a business that uses {BRAND}</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Ask its owner to open Team members in the account menu and add the email you signed in with.
        </p>
        <Button
          variant="outline" className="mt-3 w-full" aria-disabled={check.busy}
          onClick={() => void check.run(async () => {
            setSaid(null);
            await onCheck();
            setSaid("Nobody has added you yet.");
          })}
        >
          {check.busy ? "Checking…" : "Check again"}
        </Button>
        <p role="status" className="mt-2 text-sm empty:hidden">{said}</p>
        <Problem text={check.error} />
      </section>
      <section aria-labelledby={`${id}-new`} className="mt-5 border-t pt-5">
        <h2 id={`${id}-new`} className="text-sm font-medium">Setting up your own business</h2>
        <p role="status" className="mt-1 text-sm empty:hidden">
          {requested && "We have your request. You get an email when your workspace is ready."}
        </p>
        {!requested && (
          <form
            method="post" className="mt-1 space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              void request.run(async () => {
                await onRequest(name);
                setRequested(true);
              });
            }}
          >
            <p className="text-sm text-muted-foreground">We set it up by hand. Your sign-in email goes with the request.</p>
            <div>
              <Label htmlFor={`${id}-name`} className="mb-1.5">Name of your business</Label>
              <Input
                id={`${id}-name`} name="organization" autoComplete="organization" required maxLength={120}
                value={name} onChange={(event) => setName(event.target.value)}
              />
            </div>
            <TactileButton type="submit" aria-disabled={request.busy} className="w-full hover:bg-primary-hover">
              {request.busy ? "Sending…" : "Ask for a workspace"}
            </TactileButton>
          </form>
        )}
        <Problem text={request.error} />
      </section>
      <Button variant="link" className="mt-4 px-0 text-muted-foreground underline" onClick={() => void leave.run(onSignOut)}>
        Sign out
      </Button>
      <Problem text={leave.error} />
    </Screen>
  );
}

export function ServerUnavailable({ message, onRetry }: { message: string; onRetry: () => Promise<void> }) {
  const { busy, run } = useAction();
  return (
    <Screen title="The app could not be opened" text={message || "Something went wrong."}>
      <Button variant="outline" className="mt-5 w-full" aria-disabled={busy} onClick={() => void run(onRetry)}>
        {busy ? "Trying…" : "Try again"}
      </Button>
    </Screen>
  );
}
