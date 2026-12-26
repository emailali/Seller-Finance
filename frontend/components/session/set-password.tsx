"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, sessionApi } from "@/lib/api";
import { readAuthLink } from "@/lib/auth-link";
import type { PasswordSaved } from "@/lib/types";
import { tellOtherTabs } from "./session-provider";
import { LinkForm, Problem, Screen, useAction } from "./session-screens";

const SHORTEST = 12;

const NO_LINK = {
  used: "The link you opened is not complete, was used already or is too old. A link works once, usually for one hour.",
  elsewhere: "The link you opened only works in the program that asked for it. Get one from here instead.",
};

/** Where every link to choose a password leads. What such a link can look like is in lib/auth-link.ts. */
export function SetPassword() {
  const id = useId();
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [isShown, setIsShown] = useState(false);
  const [step, setStep] = useState<"loading" | "choose" | "ask" | "done">("loading");
  const [problem, setProblem] = useState<keyof typeof NO_LINK>("used");
  const [saved, setSaved] = useState<PasswordSaved | null>(null);
  const router = useRouter();
  const { busy, error, run } = useAction();

  useEffect(() => {
    const read = () => {
      const link = readAuthLink(window.location);
      // Not in the history or a screenshot. Next.js keeps its own state there.
      if (link) window.history.replaceState(window.history.state, "", window.location.pathname);
      if (link && "token" in link) {
        setToken(link.token);
        setStep("choose");
      } else {
        if (link) setProblem(link.problem);
        setStep((before) => (link || before === "loading" ? "ask" : before));
      }
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  if (step === "loading") return null;
  if (step === "done")
    return (
      <Screen
        title="Your password is set"
        text={saved?.other_devices_signed_out
          ? "Every other device was signed out."
          : "Other devices could not be signed out, and stay signed in until their session ends. Contact us if one of them is not yours."}
      >
        <Button asChild className="mt-5 w-full">
          <Link href="/" prefetch={false}>{saved?.me ? "Open the app" : "Sign in with your new password"}</Link>
        </Button>
      </Screen>
    );
  if (step === "ask" || !token)
    return (
      <Screen title="Get a new link" text={NO_LINK[problem]}>
        <LinkForm
          onSend={async (email) => {
            if (!sessionApi) throw new Error("This version has no server.");
            await sessionApi.requestPasswordLink(email);
          }}
        />
        <Button asChild variant="link" className="mt-4 px-0 text-muted-foreground underline">
          <Link href="/" prefetch={false}>Back to sign in</Link>
        </Button>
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
              const result = await sessionApi.setPassword(token, password);
              setSaved(result);
              setPassword("");
              tellOtherTabs();
              setStep("done");
              if (result.me && result.other_devices_signed_out) router.replace("/");
            } catch (cause) {
              if (cause instanceof ApiError && cause.status === 410) {
                setProblem("used");
                setStep("ask");
              }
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
          {busy ? "Saving…" : "Save password and sign in"}
        </TactileButton>
        <Problem text={error} />
      </form>
    </Screen>
  );
}
