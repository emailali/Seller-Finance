"use client";

import { Check, LoaderCircle } from "lucide-react";
import { Card } from "@/components/shared/card";
import { Button } from "@/components/ui/button";
import { STEPS, type Step } from "@/lib/uploads";
import { cn } from "@/lib/utils";
import { ViewTitle } from "./view-title";

const ORDER = Object.keys(STEPS) as Step[];

interface ProgressProps {
  step: Step;
  /** For example, "File 2 of 3". */
  detail: string | null;
  onCancel: () => void;
}

export function Progress({ step, detail, onCancel }: ProgressProps) {
  const now = ORDER.indexOf(step);
  return (
    <Card className="max-w-2xl" aria-busy>
      <ViewTitle>Reading your files</ViewTitle>
      <p className="mt-1 text-sm text-muted-foreground">
        Nothing is saved until you confirm. A large report can take a minute.
      </p>
      <p role="status" className="sr-only">{STEPS[step]}{detail && `. ${detail}`}</p>
      <ol className="mt-4 space-y-2.5 text-sm">
        {ORDER.map((name, index) => (
          <li
            key={name} aria-current={index === now ? "step" : undefined}
            className={cn("flex items-center gap-2.5", index > now && "text-muted-foreground")}
          >
            <span className="grid size-5 place-items-center" aria-hidden>
              {index < now && <Check className="size-4 text-status-matched" />}
              {index === now && <LoaderCircle className="size-4 animate-spin motion-reduce:animate-none" />}
              {index > now && <span className="size-1.5 rounded-full bg-status-incomplete" />}
            </span>
            <span className={cn(index === now && "font-medium")}>{STEPS[name]}</span>
            {index < now && <span className="sr-only">, done</span>}
            {index === now && detail && <span className="num text-xs text-muted-foreground">{detail}</span>}
          </li>
        ))}
      </ol>
      <Button variant="outline" className="mt-5" onClick={onCancel}>Cancel this upload</Button>
    </Card>
  );
}
