/**
 * Exact arithmetic, for amounts of one currency at a time.
 *
 * Amounts cross the wire and live in state as decimal strings ("1250.50"), which
 * map 1:1 to Python's Decimal. Sums happen in integer hundredths
 * of the currency (called fils here, also for cents and pence) using BigInt. No financial total is ever computed with a JavaScript float.
 */
export type DecimalString = string;

const DECIMAL = /^(-)?(\d+)(?:\.(\d{1,2})0*)?$/;

export function toFils(value: DecimalString): bigint {
  // A JSON number would be coerced by exec(), so refuse anything but a string.
  const match = typeof value === "string" ? DECIMAL.exec(value) : null;
  if (!match) throw new Error(`Not a valid amount: "${value}"`);
  const [, sign, whole, fraction = ""] = match;
  const fils = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"));
  return sign ? -fils : fils;
}

export function fromFils(fils: bigint): DecimalString {
  const abs = fils < 0n ? -fils : fils;
  const cents = (abs % 100n).toString().padStart(2, "0");
  return `${fils < 0n ? "-" : ""}${abs / 100n}.${cents}`;
}

export function sumAmounts(values: DecimalString[]): DecimalString {
  return fromFils(values.reduce((total, v) => total + toFils(v), 0n));
}

export function negate(value: DecimalString): DecimalString {
  return fromFils(-toFils(value));
}

export function isNegative(value: DecimalString): boolean {
  return toFils(value) < 0n;
}

/** Rate in basis points (500 = 5%), rounded half away from zero to the fils. */
export function rateOfFils(fils: bigint, basisPoints: bigint): bigint {
  const product = fils * basisPoints;
  const half = product < 0n ? -5000n : 5000n;
  return (product + half) / 10000n;
}

/** "-1250.5" becomes "−1,250.50". Grouping is done on the string itself. */
export function formatAmount(value: DecimalString): string {
  const normalised = fromFils(toFils(value));
  const negative = normalised.startsWith("-");
  const [whole, cents] = normalised.replace("-", "").split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+$)/g, ",");
  return `${negative ? "\u2212" : ""}${grouped}.${cents}`;
}

/**
 * Whole number for chart geometry ONLY (pixel positions and axis ticks).
 * Axis ticks are the only place it is shown. Never sum or store the result, and
 * show amounts from the original string.
 */
export function toPlotValue(value: DecimalString): number {
  return Number(toFils(value) / 100n);
}

/** The same, in whole fils, for charts of small amounts. */
export function toPlotFils(value: DecimalString): number {
  return Number(toFils(value));
}

export type AmountInput =
  | { ok: true; value: DecimalString }
  | { ok: false; reason: string };

const PLAIN = /^\d+(\.\d*)?$/;
const GROUPED = /^\d{1,3}([, ]\d{3})+(\.\d*)?$/;

interface AmountRules {
  allowZero?: boolean;
  /** Of the field. Its code can stand before or after the number, and another one is refused. */
  currency?: string | null;
}

/** Validates what a person typed. Accepts "1250.5", "1,250.50" and, in a field for USD, "USD 1,250". */
export function parseAmountInput(raw: string, { allowZero = false, currency = null }: AmountRules = {}): AmountInput {
  const code = /^\s*([a-z]{3})(?![a-z])|(?<![a-z])([a-z]{3})\s*$/i.exec(raw);
  const named = (code?.[1] ?? code?.[2])?.toUpperCase();
  if (currency && named && named !== currency)
    return { ok: false, reason: `This field is in ${currency}, not in ${named}.` };
  const text = raw
    .replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660))
    .replace(currency ? new RegExp(`^\\s*${currency}|${currency}\\s*$`, "gi") : "", "")
    .replace(/\s/g, " ")
    .trim();
  if (!text) return { ok: false, reason: "Enter an amount." };
  if (text.startsWith("-"))
    return { ok: false, reason: "Enter a positive amount. Use Reverse to cancel an entry." };
  if (!PLAIN.test(text) && !GROUPED.test(text))
    return { ok: false, reason: "Use digits only, such as 1250.50." };
  const [whole, fraction = ""] = text.replace(/[, ]/g, "").split(".");
  if (fraction.length > 2) return { ok: false, reason: "Use at most two decimal places." };
  if (whole.replace(/^0+/, "").length > 12)
    return { ok: false, reason: "That amount is too large." };
  const fils = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"));
  if (fils === 0n && !allowZero) return { ok: false, reason: "Enter an amount above zero." };
  return { ok: true, value: fromFils(fils) };
}
