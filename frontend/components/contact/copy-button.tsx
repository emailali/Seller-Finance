"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";

/** Copies on one click. Where the browser refuses, the text appears selected, ready for the keyboard. */
export function CopyButton({ text, label }: { text: () => string; label: string }) {
  const [state, setState] = useState<"idle" | "copied" | { manual: string }>("idle");
  async function copy() {
    const value = text();
    try {
      await navigator.clipboard.writeText(value);
      setState("copied");
      setTimeout(() => setState((now) => (now === "copied" ? "idle" : now)), 2500);
    } catch {
      setState({ manual: value });
    }
  }
  return (
    <>
      <Button type="button" variant="outline" size="sm" onClick={() => void copy()}>
        {state === "copied" ? <Check aria-hidden /> : <Copy aria-hidden />} {label}
      </Button>
      <span role="status" className="sr-only">{state === "copied" ? "Copied" : ""}</span>
      {typeof state === "object" && (
        <textarea
          readOnly autoFocus aria-label="Copy this text" value={state.manual} rows={6}
          onFocus={(event) => event.target.select()}
          className="num mt-1 w-full basis-full rounded-md border bg-subtle p-2 text-xs"
        />
      )}
    </>
  );
}
