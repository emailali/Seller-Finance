// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import { ApiError } from "@/lib/api";
import type { PasswordSaved } from "@/lib/types";

const mocks = vi.hoisted(() => ({ calls: [] as unknown[][], refuse: null as Error | null, saved: {} as unknown, went: [] as string[] }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  sessionApi: {
    setPassword: async (...given: unknown[]) => { mocks.calls.push(given); if (mocks.refuse) throw mocks.refuse; return mocks.saved; },
    requestPasswordLink: async (...given: unknown[]) => { mocks.calls.push(given); if (mocks.refuse) throw mocks.refuse; },
  },
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/set-password", useRouter: () => ({ replace: (to: string) => mocks.went.push(to) }),
}));

import { SetPassword } from "./set-password";
import { SignIn } from "./session-screens";

const TOKEN = "ab".repeat(28);
const ME = { user: { id: "u" }, organizations: [], active_organization_id: null, csrf_token: "t" };
const SAVED: PasswordSaved = { me: ME, other_devices_signed_out: true };
beforeEach(() => {
  mocks.calls = [];
  mocks.went = [];
  mocks.saved = SAVED;
  mocks.refuse = null;
  window.history.replaceState(null, "", "/set-password");
});
afterEach(cleanup);

test("the token leaves the address bar at once and is used only with the new password", async () => {
  window.history.replaceState(null, "", `/set-password#${TOKEN}`);
  render(<SetPassword />);
  const user = userEvent.setup();
  const password = await screen.findByLabelText<HTMLInputElement>("New password");
  assert.equal(window.location.href.includes(TOKEN), false);
  assert.deepEqual([password.type, password.autocomplete, mocks.calls.length], ["password", "new-password", 0]);
  await user.click(screen.getByLabelText("Show password"));
  assert.equal(password.type, "text");
  await user.type(password, "four plain words here");
  const otherTab = new BroadcastChannel("ledgerpulse.session");
  const told = new Promise((resolve) => { otherTab.onmessage = ({ data }) => resolve(data); });
  await user.click(screen.getByRole("button", { name: "Save password and sign in" }));
  await waitFor(() => assert.deepEqual(mocks.went, ["/"]));
  assert.deepEqual(mocks.calls, [[TOKEN, "four plain words here"]]);
  assert.equal(await told, "changed");
  otherTab.close();
});

test.each([
  ["not signed in", { me: null, other_devices_signed_out: true }, "Sign in with your new password", /Every other device was signed out/],
  ["other devices stay", { me: ME, other_devices_signed_out: false }, "Open the app", /Other devices could not be signed out/],
])("a saved password is never called a bad link: %s", async (_, saved, link, text) => {
  mocks.saved = saved;
  window.history.replaceState(null, "", `/set-password#${TOKEN}`);
  render(<SetPassword />);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("New password"), "four plain words here");
  await user.click(screen.getByRole("button", { name: "Save password and sign in" }));
  await screen.findByRole("heading", { name: "Your password is set" });
  assert.equal(screen.getByRole("link", { name: link }).getAttribute("href"), "/");
  assert.ok(screen.getByText(text));
  assert.deepEqual(mocks.went, []);
});

test("a link from an email of Supabase works too, and nothing of it stays in the address bar", async () => {
  window.history.replaceState(null, "", "/set-password#access_token=a.b.c&refresh_token=r&type=invite");
  render(<SetPassword />);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("New password"), "four plain words here");
  assert.equal(window.location.href.endsWith("/set-password"), true);
  await user.click(screen.getByRole("button", { name: "Save password and sign in" }));
  await waitFor(() => assert.deepEqual(mocks.calls, [["a.b.c", "four plain words here"]]));
});

test.each([
  ["#error=access_denied&error_code=otp_expired", /used already or is too old/], ["?code=0123", /only works in the program that asked/],
])("a link that cannot work says why and offers a new one: %s", async (tail, reason) => {
  window.history.replaceState(null, "", `/set-password${tail}`);
  render(<SetPassword />);
  await screen.findByRole("heading", { name: "Get a new link" });
  assert.ok(screen.getByText(reason));
  assert.equal(window.location.href.endsWith("/set-password"), true);
  assert.ok(screen.getByRole("button", { name: "Email me a link" }));
});

test("a used link leads to a new one, and another problem keeps the form", async () => {
  window.history.replaceState(null, "", `/set-password#${TOKEN}`);
  render(<SetPassword />);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("New password"), "four plain words here");
  mocks.refuse = new ApiError("Sign-in is not available right now.", 503);
  await user.click(screen.getByRole("button", { name: "Save password and sign in" }));
  await waitFor(() => assert.match(screen.getByRole("alert").textContent ?? "", /not available right now/));
  assert.equal(screen.getByLabelText<HTMLInputElement>("New password").value, "four plain words here");
  mocks.refuse = new ApiError("This link was used already or is too old.", 410);
  await user.click(screen.getByRole("button", { name: "Save password and sign in" }));
  await screen.findByRole("heading", { name: "Get a new link" });
  mocks.refuse = null;
  await user.type(screen.getByLabelText("Email"), "mona@example.com");
  await user.click(screen.getByRole("button", { name: "Email me a link" }));
  await screen.findByText(/has an account, a link is on its way/);
  assert.deepEqual(mocks.calls.at(-1), ["mona@example.com"]);
});

test("without a token there is no form for a password", async () => {
  render(<SetPassword />);
  await screen.findByRole("heading", { name: "Get a new link" });
  assert.equal(screen.queryByLabelText("New password"), null);
  // Someone who has a password already must not be stuck here.
  assert.equal(screen.getByRole("link", { name: "Back to sign in" }).getAttribute("href"), "/");
});

test("the sign-in page keeps the address that was typed, and says when no link can be sent", async () => {
  const asked: string[] = [];
  let refuse = true;
  render(<SignIn ended={false} onSignIn={async () => {}} onForgot={async (email) => {
    asked.push(email);
    if (refuse) throw new Error("Emails cannot be sent right now.");
  }} />);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), "mona@example.com");
  await user.click(screen.getByRole("button", { name: "Forgot your password?" }));
  assert.equal(screen.getByLabelText<HTMLInputElement>("Email").value, "mona@example.com");
  await user.click(screen.getByRole("button", { name: "Email me a link" }));
  await waitFor(() => assert.match(screen.getByRole("alert").textContent ?? "", /cannot be sent/));
  refuse = false;
  await user.click(screen.getByRole("button", { name: "Email me a link" }));
  await screen.findByText(/a link is on its way/);
  assert.deepEqual(asked, ["mona@example.com", "mona@example.com"]);
  await user.click(screen.getByRole("button", { name: "Back to sign in" }));
  assert.ok(screen.getByRole("button", { name: "Sign in" }));
});
