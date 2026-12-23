"use client";

import { LayoutGroup, motion } from "framer-motion";
import { RadioGroup } from "radix-ui";
import { useId } from "react";
import { cn } from "@/lib/utils";

interface SegmentedProps<T extends string> {
  label: string;
  value: T;
  onValueChange: (value: T) => void;
  options: readonly { value: T; label: string }[];
  className?: string;
}

/** Radio group with a sliding pill. Arrow keys move between options. */
export function Segmented<T extends string>({
  label, value, onValueChange, options, className,
}: SegmentedProps<T>) {
  const id = useId();
  return (
    <LayoutGroup id={id}>
      <RadioGroup.Root
        aria-label={label}
        value={value}
        onValueChange={(next) => onValueChange(next as T)}
        orientation="horizontal"
        className={cn("inline-flex w-fit rounded-lg border bg-subtle p-0.5", className)}
      >
        {options.map((option) => (
          <RadioGroup.Item
            key={option.value}
            value={option.value}
            className="relative h-7 flex-1 rounded-md px-2.5 max-[374px]:px-1 text-xs font-medium whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground data-[state=checked]:text-foreground"
          >
            {option.value === value && (
              <motion.span
                layoutId="segment-pill"
                className="absolute inset-0 rounded-md border bg-card shadow-xs"
                transition={{ type: "spring", stiffness: 480, damping: 36 }}
              />
            )}
            <span className="relative">{option.label}</span>
          </RadioGroup.Item>
        ))}
      </RadioGroup.Root>
    </LayoutGroup>
  );
}
