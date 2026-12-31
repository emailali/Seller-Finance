"use client";

import { CURRENCIES } from "@/lib/codes";
import type { CurrencyCode } from "@/lib/types";
import { cn } from "@/lib/utils";

const COMMON = ["AED", "USD", "GBP", "EUR", "SAR"];
const names = new Intl.DisplayNames("en", { type: "currency", fallback: "none" });
const nameOf = (code: CurrencyCode) => {
  const name = names.of(code);
  return name ? `${code}, ${name}` : code;
};

interface CurrencySelectProps extends Omit<React.ComponentProps<"select">, "value" | "onChange"> {
  /** Empty while nothing is chosen. */
  value: CurrencyCode | "";
  onValueChange: (code: CurrencyCode) => void;
  /** The likely ones, at the top. */
  first?: CurrencyCode[];
  /** Only these can be chosen. */
  only?: CurrencyCode[];
}

/** The browser's own list, because it can be searched by typing and is easy to use on a phone. */
export function CurrencySelect({ value, onValueChange, first = [], only, className, ...props }: CurrencySelectProps) {
  const top = only ?? [...new Set([...first, ...COMMON])].filter((code) => CURRENCIES.includes(code));
  return (
    <select
      value={value} onChange={(event) => onValueChange(event.target.value)}
      className={cn(
        "h-9 w-full rounded-md border border-input bg-card px-2.5 text-sm text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 aria-invalid:border-destructive",
        className,
      )}
      {...props}
    >
      {value === "" && <option value="" disabled>Choose a currency</option>}
      {value !== "" && !CURRENCIES.includes(value) && <option value={value}>{value}</option>}
      <optgroup label={only ? "Saved" : first.length > 0 ? "Likely" : "Common"}>
        {top.map((code) => <option key={code} value={code}>{nameOf(code)}</option>)}
      </optgroup>
      {!only && <optgroup label="All currencies">
        {CURRENCIES.filter((code) => !top.includes(code)).map((code) => <option key={code} value={code}>{nameOf(code)}</option>)}
      </optgroup>}
    </select>
  );
}
