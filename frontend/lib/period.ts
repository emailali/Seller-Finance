export type PeriodPreset = "this-month" | "last-month" | "last-90-days" | "custom";
/** Inclusive calendar dates, "YYYY-MM-DD", in UAE time. */
export type Period = { from: string; to: string };

const DAY = 86_400_000;
const toUtc = (iso: string) => Date.parse(`${iso}T00:00:00Z`);
const toIso = (utc: number) => new Date(utc).toISOString().slice(0, 10);

export function todayInUae(now = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Dubai", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(now);
}

export const addDays = (iso: string, days: number) => toIso(toUtc(iso) + days * DAY);
export const startOfMonth = (iso: string) => `${iso.slice(0, 7)}-01`;
/** The whole months of these days. Null without any day. */
export function monthsOf(days: string[]): Period | null {
  const sorted = days.toSorted();
  const last = sorted.at(-1);
  if (!last) return null;
  return { from: startOfMonth(sorted[0]), to: addDays(startOfMonth(addDays(startOfMonth(last), 31)), -1) };
}
export const daysInPeriod = ({ from, to }: Period) => (toUtc(to) - toUtc(from)) / DAY + 1;
export const isInPeriod = (iso: string, { from, to }: Period) => iso >= from && iso <= to;
/** Dated after today in the UAE, so not an actual cost yet. */
export const isScheduled = (iso: string, today: string) => iso > today;

export function resolvePreset(preset: Exclude<PeriodPreset, "custom">, today: string): Period {
  if (preset === "this-month") return { from: startOfMonth(today), to: today };
  if (preset === "last-90-days") return { from: addDays(today, -89), to: today };
  const lastDay = addDays(startOfMonth(today), -1);
  return { from: startOfMonth(lastDay), to: lastDay };
}

export function eachDay({ from, to }: Period): string[] {
  return Array.from({ length: daysInPeriod({ from, to }) }, (_, i) => addDays(from, i));
}

const short = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short" });
const long = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC", day: "numeric", month: "short", year: "numeric",
});
export const formatDay = (iso: string) => short.format(toUtc(iso));
export const formatDate = (iso: string) => long.format(toUtc(iso));
export function formatPeriod({ from, to }: Period): string {
  if (from === to) return formatDate(to);
  return `${from.slice(0, 4) === to.slice(0, 4) ? formatDay(from) : formatDate(from)} to ${formatDate(to)}`;
}
