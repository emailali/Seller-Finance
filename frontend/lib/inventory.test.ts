import assert from "node:assert/strict";
import { test } from "vitest";
import { followWording, looksLikeInventory } from "./inventory.ts";

test("flags inventory wording", () => {
  for (const text of [
    "New stock from Dragon Mart", "INVENTORY top-up", "merchandise",
    "Supplier  purchase #12", "replenishment", "Restocking FBA",
  ]) assert.equal(looksLikeInventory(text), true, text);
});

test("leaves ordinary expenses alone", () => {
  for (const text of ["Office rent", "Christmas stockings for staff", "Supplier lunch", ""])
    assert.equal(looksLikeInventory(text), false, text);
  assert.equal(looksLikeInventory("Trip", "to buy stock"), true);
});

test("flags resale, hyphenated and Arabic wording", () => {
  for (const text of ["Goods for resale", "Supplier-purchase PO 12", "Purchase from supplier", "شراء بضاعة"])
    assert.equal(looksLikeInventory(text), true, text);
});

test("treatment follows the wording but never overrides a saved or chosen one", () => {
  const saved = { treatment: "excluded_inventory", chosen: true } as const;
  assert.deepEqual(followWording(saved, true, false), saved);
  assert.deepEqual(followWording(saved, false, false), saved);
  const ordinary = { treatment: "operating", chosen: true } as const;
  assert.equal(followWording(ordinary, false, true).treatment, "excluded_inventory");
  assert.deepEqual(followWording(ordinary, true, true), ordinary);
  assert.equal(followWording({ treatment: "excluded_inventory", chosen: false }, true, false).treatment, "operating");
});
