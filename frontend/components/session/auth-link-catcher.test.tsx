// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, test, vi } from "vitest";
import { AuthLinkCatcher } from "./auth-link-catcher";

const INVITE = "#access_token=a.b.c&token_type=bearer&type=invite";
let went: string[] = [];
let address = new URL("https://app.ledgerpulse.org/");
beforeEach(() => {
  went = [];
  vi.stubGlobal("location", {
    get hash() { return address.hash; }, get search() { return address.search; }, get pathname() { return address.pathname; },
    get origin() { return address.origin; },
    replace: (to: string) => went.push(to),
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const open = (at: string) => { address = new URL(at); render(<AuthLinkCatcher />); return went; };

test.each([
  [`https://app.ledgerpulse.org/${INVITE}`, INVITE],
  [`https://ledgerpulse.org/${INVITE}`, INVITE],
  [`https://app.ledgerpulse.org/analytics${INVITE}`, INVITE],
  ["https://app.ledgerpulse.org/#error=access_denied&error_code=otp_expired", "#error=access_denied&error_code=otp_expired"],
  ["https://app.ledgerpulse.org/?token_hash=0123&type=invite", "?token_hash=0123&type=invite"],
  [`https://app.ledgerpulse.org/welcome${INVITE}`, INVITE],
])("%s goes on to the page for the password, with the token", (at, tail) => {
  assert.deepEqual(open(at), [`https://app.ledgerpulse.org/set-password${tail}`]);
});

test("another address of the app, as in development, keeps the person there", () => {
  assert.deepEqual(open(`http://localhost:3000/${INVITE}`), [`http://localhost:3000/set-password${INVITE}`]);
});

test.each([
  "https://app.ledgerpulse.org/", "https://ledgerpulse.org/#pricing", `https://app.ledgerpulse.org/set-password${INVITE}`,
  "https://app.ledgerpulse.org/analytics?from=2026-01-01", `https://ledgerpulse.org/#${"ab".repeat(28)}`,
])("%s stays", (at) => assert.deepEqual(open(at), []));
