"use client";

import { Info } from "lucide-react";
import { Popover } from "radix-ui";
import { cn } from "@/lib/utils";

interface InfoTipProps {
  /** What the note is about, for screen readers. */
  about: string;
  className?: string;
  children: React.ReactNode;
}

/** A note behind a small button. It opens on a tap or a key press, where a hover tooltip would not. */
export function InfoTip({ about, className, children }: InfoTipProps) {
  return (
    <Popover.Root>
      <Popover.Trigger
        aria-label={`About ${about}`}
        className={cn(
          "-m-1.5 grid size-7 shrink-0 place-items-center rounded-md text-muted-foreground/80 hover:text-foreground data-[state=open]:text-foreground",
          className,
        )}
      >
        <Info className="size-3.5" aria-hidden />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end" sideOffset={6} collisionPadding={12} aria-label={`About ${about}`}
          className="z-50 max-w-72 space-y-1.5 rounded-lg border bg-popover px-3 py-2.5 text-xs leading-relaxed text-popover-foreground shadow-lg outline-none"
        >
          {children}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
