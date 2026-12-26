"use client";

import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, sessionApi } from "@/lib/api";
import { LinkForm, Problem, Screen, useAction } from "./session-screens";

const SHORTEST = 12;

/** The token is behind the # of the address, so no server and no other site ever sees it there. */
export function SetPassword() {
  const id = useId();
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [isShown, setIsShown] = useState(false);
  const [step, setStep] = useState<"loading" | "choose" | "ask" | "done">("loading");
  const { busy, error, run } = useAction();

  useEffect(() => {
    const read = () => {
      const found = window.location.hash.slice(1);
      if (found) window.history.replaceState(null, "", window.location.pathname); // not in the history or a screenshot
      setToken((before) => found || before);
      setStep((before) => (found ? "choose" : before === "loading" ? "ask" : before));
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  if (step === "loading") return null;
  if (step === "done")
    return (
      <Screen title="Your password is set" text="Every device was signed out. Sign in with your new password.">
        <Button asChild className="mt-5 w-full"><Link href="/" prefetch={false}>Sign in</Link></Button>
      </Screen>
    );
  if (step === "ask" || !token)
    return (
      <Screen title="Get a new link" text="The link you opened is not complete, was used already or is too old.">
        <LinkForm
          onSend={async (email) => {
            if (!sessionApi) throw new Error("This version has no server.");
            await sessionApi.requestPasswordLink(email);
          }}
        />
      </Screen>
    );
  return (
    <Screen title="Choose your password" text={`Use at least ${SHORTEST} characters. A few words in a row are easy to remember.`}>
      <form
        method="post" className="mt-5 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            if (!sessionApi) throw new Error("This version has no server.");
            try {
              await sessionApi.setPassword(token, password);
              setStep("done");
            } catch (cause) {
              if (cause instanceof ApiError && cause.status === 410) setStep("ask");
              throw cause;
            }
          });
        }}
      >
        <div>
          <Label htmlFor={`${id}-password`} className="mb-1.5">New password</Label>
          <Input
            id={`${id}-password`} name="password" type={isShown ? "text" : "password"} autoComplete="new-password"
            required minLength={SHORTEST} maxLength={72} autoFocus
            value={password} onChange={(event) => setPassword(event.target.value)}
          />
          <label className="mt-2.5 flex w-fit items-center gap-2 text-sm text-muted-foreground">
            <input
              type="checkbox" checked={isShown} onChange={(event) => setIsShown(event.target.checked)}
              className="size-4 accent-primary outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
            />
            Show password
          </label>
        </div>
        <TactileButton type="submit" aria-disabled={busy} className="w-full hover:bg-primary-hover">
          {busy ? "Saving…" : "Save password"}
        </TactileButton>
        <Problem text={error} />
      </form>
    </Screen>
  );
}
