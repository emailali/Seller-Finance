import assert from "node:assert/strict";
import { test } from "vitest";
import { EXPORT_KINDS } from "@/lib/api";
import { input, join, newKey, newOwner } from "./browser";

const query = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;

test("every file that the menu offers arrives, and text cannot run as a formula", async () => {
  const owner = await newOwner();
  await owner.run((api) => api.createExpense(input({ description: "=1+1", amount: "10.50" }), newKey()));
  for (const kind of EXPORT_KINDS) {
    const file = await owner.run((api) => api.exportTable(kind, query));
    assert.match(file.type, /^text\/csv/, kind);
    const bytes = new Uint8Array(await file.arrayBuffer());
    assert.deepEqual([...bytes.slice(0, 3)], [0xef, 0xbb, 0xbf], kind);
  }
  assert.match(owner.last.text, /,"'=1\+1",.*,10\.50,/);
});

test("all records are for owners", async () => {
  const owner = await newOwner();
  const file = await owner.run((api) => api.exportEverything());
  assert.deepEqual([...new Uint8Array(await file.arrayBuffer()).slice(0, 2)], [0x50, 0x4b]);
  const accountant = await join(owner, "accountant");
  await accountant.refused(403, /Only an owner/, (api) => api.exportEverything());
});

test("a wrong range is one readable sentence", async () => {
  const owner = await newOwner();
  await owner.refused(422, /first date/, (api) => api.exportTable("orders", { ...query, from: "2026-02-01" }));
});
