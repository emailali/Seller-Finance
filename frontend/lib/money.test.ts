import assert from "node:assert/strict";
import { test } from "vitest";
import {
  formatAmount, fromFils, parseAmountInput, rateOfFils, sumAmounts, toFils,
} from "./money.ts";

test("sums exactly where floats drift", () => {
  assert.equal(sumAmounts(["0.10", "0.20"]), "0.30");
  assert.equal(sumAmounts(Array(1000).fill("0.01")), "10.00");
  assert.equal(sumAmounts(["9007199254740993.01", "0.01"]), "9007199254740993.02");
  assert.equal(sumAmounts(["100.00", "-100.00"]), "0.00");
  assert.equal(sumAmounts([]), "0.00");
});

test("round-trips amounts, including small negatives", () => {
  assert.equal(fromFils(toFils("-0.05")), "-0.05");
  assert.equal(toFils("12.5"), 1250n);
  assert.equal(toFils("12.5000"), 1250n);
  assert.throws(() => toFils("12.345"));
  assert.throws(() => toFils("1e3"));
  assert.throws(() => toFils(1250.5 as unknown as string));
});

test("formats with grouping and a real minus sign", () => {
  assert.equal(formatAmount("1234567.5"), "1,234,567.50");
  assert.equal(formatAmount("-999.99"), "\u2212999.99");
  assert.equal(formatAmount("-1000"), "\u22121,000.00");
});

test("rounds rates half away from zero", () => {
  assert.equal(rateOfFils(10n, 500n), 1n);
  assert.equal(rateOfFils(-10n, 500n), -1n);
  assert.equal(rateOfFils(9n, 500n), 0n);
});

test("parses typed amounts", () => {
  const value = (raw: string) => {
    const parsed = parseAmountInput(raw, { currency: "AED" });
    return parsed.ok ? parsed.value : null;
  };
  assert.equal(value("1,250.5"), "1250.50");
  assert.equal(value("AED 1250"), "1250.00");
  assert.equal(value("1250 aed"), "1250.00");
  const other = parseAmountInput("USD 50", { currency: "AED" });
  assert.ok(!other.ok && other.reason === "This field is in AED, not in USD.");
  assert.equal(value("٥٠"), "50.00");
  assert.equal(value("007"), "7.00");
  assert.equal(value(" 1 250.50 "), "1250.50");
  for (const bad of ["", "abc", "1.250,50", "12,50", "1.234", "-5", "0", "0.00", "1e5", ".", "12 50", "1 2"])
    assert.equal(value(bad), null, bad);
});
