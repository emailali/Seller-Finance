import assert from "node:assert/strict";
import { test } from "vitest";
import { daysInPeriod, eachDay, isInPeriod, isScheduled, monthsOf, resolvePreset, todayInUae } from "./period.ts";

test("uses the UAE calendar day", () => {
  assert.equal(todayInUae(new Date("2026-12-31T20:30:00Z")), "2027-01-01");
  assert.equal(todayInUae(new Date("2026-12-31T19:30:00Z")), "2026-12-31");
});

test("resolves presets across month and year ends", () => {
  assert.deepEqual(resolvePreset("last-month", "2027-01-05"), { from: "2026-12-01", to: "2026-12-31" });
  assert.deepEqual(resolvePreset("last-month", "2028-03-31"), { from: "2028-02-01", to: "2028-02-29" });
  assert.deepEqual(resolvePreset("this-month", "2026-12-23"), { from: "2026-12-01", to: "2026-12-23" });
  assert.equal(daysInPeriod(resolvePreset("last-90-days", "2026-12-23")), 90);
  assert.equal(eachDay({ from: "2026-12-23", to: "2026-12-23" }).length, 1);
});

test("an entry is scheduled until its UAE date arrives, and no preset reaches it", () => {
  const cheque = "2027-01-01";
  const before = todayInUae(new Date("2026-12-31T19:59:59Z"));
  const after = todayInUae(new Date("2026-12-31T20:00:00Z"));
  assert.equal(isScheduled(cheque, before), true);
  assert.equal(isScheduled(cheque, after), false);
  for (const preset of ["this-month", "last-month", "last-90-days"] as const)
    assert.equal(isInPeriod(cheque, resolvePreset(preset, before)), false, preset);
  assert.equal(isInPeriod(cheque, resolvePreset("this-month", after)), true);
});

test("the months of some days", () => {
  assert.deepEqual(monthsOf(["2026-11-25", "2026-11-04"]), { from: "2026-11-01", to: "2026-11-30" });
  assert.deepEqual(monthsOf(["2027-02-03", "2026-12-31"]), { from: "2026-12-01", to: "2027-02-28" });
  assert.equal(monthsOf([]), null);
});
