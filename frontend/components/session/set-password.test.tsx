// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import { ApiError } from "@/lib/api";

const mocks = vi.hoisted(() => ({ calls: [] as unknown[][], refuse: null as Error | null }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  sessionApi: {
    setPassword: async (...given: unknown[]) => { mocks.calls.push(given); if (mocks.refuse) throw mocks.refuse; },
    requestPasswordLink: async (...given: unknown[]) => { mocks.calls.push(given); if (mocks.refuse) throw mocks.refuse; },
  },
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/set-password" }));

import { SetPassword } from "./set-password";
import { SignIn } from "./session-screens";

const TOKEN = "ab".repeat(28);
beforeEach(() => {
  mocks.calls = [];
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
  await user.click(screen.getByRole("button", { name: "Save password" }));
  await screen.findByRole("heading", { name: "Your password is set" });
  assert.deepEqual(mocks.calls, [[TOKEN, "four plain words here"]]);
  assert.equal(screen.getByRole("link", { name: "Sign in" }).getAttribute("href"), "/");
});

test("a used link leads to a new one, and another problem keeps the form", async () => {
  window.history.replaceState(null, "", `/set-password#${TOKEN}`);
  render(<SetPassword />);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("New password"), "four plain words here");
  mocks.refuse = new ApiError("Sign-in is not available right now.", 503);
  await user.click(screen.getByRole("button", { name: "Save password" }));
  await waitFor(() => assert.match(screen.getByRole("alert").textContent ?? "", /not available right now/));
  assert.equal(screen.getByLabelText<HTMLInputElement>("New password").value, "four plain words here");
  mocks.refuse = new ApiError("This link was used already or is too old.", 410);
  await user.click(screen.getByRole("button", { name: "Save password" }));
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
