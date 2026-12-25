import assert from "node:assert/strict";
import { test, vi } from "vitest";
import { LEAD_MARKETPLACES, LEAD_REGIONS } from "@/lib/codes";
import type { Lead } from "@/lib/leads";
import { API_URL, newKey, ORIGIN } from "./browser";

/** A visitor has no cookie, so this needs no browser. Node sends no Origin of its own. */
async function client() {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", API_URL);
  vi.resetModules();
  const real = fetch;
  vi.stubGlobal("fetch", (url: string, init: RequestInit) =>
    real(url, { ...init, headers: { ...(init.headers as Record<string, string>), Origin: ORIGIN } }));
  return (await import("@/lib/leads")).sendLead;
}
const lead = (more: Partial<Lead> = {}): Lead => ({
  name: "Mona Example", email: `${newKey()}@example.com`, region: LEAD_REGIONS[0], marketplace: LEAD_MARKETPLACES[0],
  notes: "", source: "welcome", website: "", ...more,
});

test("the form of the public page is saved, and a refusal says why", async () => {
  const send = await client();
  await send(lead());
  await send(lead({ marketplace: null, notes: "Hello", source: "pricing-starter" }));
  await assert.rejects(send(lead({ email: "nobody" })), /email/i);
  await assert.rejects(send(lead({ region: "Atlantis" as Lead["region"] })), /region/i);
});
