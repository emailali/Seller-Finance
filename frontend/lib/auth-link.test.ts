import assert from "node:assert/strict";
import { test } from "vitest";
import { readAuthLink } from "./auth-link";

const JWT = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl";
const read = (tail: string) => {
  const { hash, search } = new URL(`https://app.example/${tail}`);
  return readAuthLink({ hash, search });
};

/** The long ones are what Supabase Auth v2.189.0 answered on 2026-12-26, with other tokens. */
test.each([
  [`#${"ab".repeat(28)}`, { token: "ab".repeat(28) }],
  ["?token_hash=pkce_0123456789abcdef&type=invite", { token: "pkce_0123456789abcdef" }],
  [`#access_token=${JWT}&expires_at=1798326972&expires_in=3600&refresh_token=x1&sb=&token_type=bearer&type=invite`, { token: JWT }],
  [`#access_token=${JWT}&refresh_token=x1&token_type=bearer&type=recovery`, { token: JWT }],
  ["#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid+or+has+expired&sb=", { problem: "used" }],
  ["?error=access_denied&error_code=otp_expired#error=access_denied", { problem: "used" }],
  ["?code=5f0b3c1e-1111-4222-8333-944455556666", { problem: "elsewhere" }],
  ["", null],
  ["#", null],
  ["#main", null],
  ["?from=2026-01-01", null],
])("%s", (tail, expected) => assert.deepEqual(read(tail), expected));
