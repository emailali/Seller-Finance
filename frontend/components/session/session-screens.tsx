"use client";

import { ChevronRight, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";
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

function Screen({ title, text, children }: { title: string; text: string; children: React.ReactNode }) {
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
function useAction() {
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
function Problem({ text }: { text: string | null }) {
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
}

export function SignIn({ ended, onSignIn }: SignInProps) {
  const id = useId();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  return (
    <Screen
      title={ended ? "Please sign in again" : "Sign in"}
      text={ended ? "Your session has ended. An entry you were typing is kept." : "Accounts are by invitation only."}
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

interface ChooseOrganizationProps {
  organizations: Organization[];
  onChoose: (id: string) => Promise<void>;
  onSignOut: () => Promise<void>;
}

export function ChooseOrganization({ organizations, onChoose, onSignOut }: ChooseOrganizationProps) {
  const { busy, error, run } = useAction();
  return (
    <Screen title="Choose an organization" text="You can switch later from the account menu.">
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

export function NoOrganization({ onSignOut }: { onSignOut: () => Promise<void> }) {
  const { error, run } = useAction();
  return (
    <Screen
      title="No organization yet"
      text="Your account is not a member of any organization. Ask an owner to add you, or contact us to set yours up."
    >
      <Problem text={error} />
      <Button variant="outline" className="mt-5 w-full" onClick={() => void run(onSignOut)}>Sign out</Button>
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
