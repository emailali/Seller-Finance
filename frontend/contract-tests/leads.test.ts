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

/** This server has no mail service, and the form must say so instead of thanking the visitor. */
test("a message that is saved and not emailed is an error, and a refusal says why", async () => {
  const send = await client();
  await assert.rejects(send(lead()), /We saved your message, but it did not reach our inbox: email is not set up/);
  await assert.rejects(send(lead({ marketplace: null, notes: "Hello", source: "pricing-starter" })), /We saved your message/);
  await send(lead({ website: "https://example.com" }));
  await assert.rejects(send(lead({ email: "nobody" })), /email/i);
  await assert.rejects(send(lead({ region: "Atlantis" as Lead["region"] })), /region/i);
});
