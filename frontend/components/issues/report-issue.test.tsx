// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { Issue } from "@/lib/issues";

const mocks = vi.hoisted(() => ({
  report: null as unknown as (issue: unknown) => Promise<void>, session: null as unknown, pathname: "/analytics",
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()), issuesApi: { reportIssue: (issue: unknown) => mocks.report(issue) },
}));
vi.mock("@/components/session/session-provider", () => ({ useSession: () => mocks.session }));
vi.mock("next/navigation", () => ({ usePathname: () => mocks.pathname }));

import { ReportIssue } from "./report-issue";

let sent: Issue[];
beforeEach(() => {
  sent = [];
  mocks.pathname = "/analytics";
  mocks.session = { organization: { id: "o1", name: "Mona Trading", role: "viewer" } };
  mocks.report = async (issue) => { sent.push(issue as Issue); };
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(cleanup);

const trigger = () => screen.getByRole("button", { name: "Report an issue with this page" });

async function open() {
  const user = userEvent.setup();
  render(<ReportIssue />);
  await user.click(trigger());
  return { user, drawer: await screen.findByRole("dialog", { name: "Report an issue" }) };
}

test("nobody sees it without a sign-in", () => {
  mocks.session = null;
  const { container } = render(<ReportIssue />);
  assert.equal(container.innerHTML, "");
});

test("it opens with the keyboard, holds the focus, and gives it back on Escape", async () => {
  const user = userEvent.setup();
  render(<ReportIssue />);
  await user.tab();
  assert.equal(document.activeElement, trigger());
  assert.match(trigger().className, /focus-visible:ring/);
  assert.match(trigger().textContent ?? "", /Report an issue/);
  await user.keyboard("{Enter}");
  const drawer = await screen.findByRole("dialog", { name: "Report an issue" });
  assert.ok(drawer.contains(document.activeElement));
  for (const role of ["combobox", "textbox", "checkbox"]) assert.ok(within(drawer).getByRole(role), role);
  await user.keyboard("{Escape}");
  await waitFor(() => assert.equal(screen.queryByRole("dialog"), null));
  assert.equal(document.activeElement, trigger());
});

test("it sends what was typed and four facts, and nothing else", async () => {
  window.history.replaceState(null, "", "/analytics?order=404-1234567-7654321");
  const { user, drawer } = await open();
  await user.type(within(drawer).getByLabelText(/What happened/), "The payout looks wrong");
  await user.click(screen.getByRole("button", { name: "Send report" }));
  await screen.findByText("Your report was sent");
  const [{ reference, occurred_at, ...rest }] = sent;
  assert.deepEqual(rest, {
    kind: "wrong_figure", message: "The payout looks wrong", page: "/analytics", build: "unknown",
    viewport: `${window.innerWidth}x${window.innerHeight}`, wants_answer: false,
  });
  assert.match(reference, /^[0-9a-f-]{36}$/);
  assert.match(occurred_at, /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
  assert.match(screen.getByText(/^Reference/).textContent ?? "", new RegExp(reference.slice(0, 8)));
  assert.equal(JSON.stringify(sent).includes("404-1234567"), false);
  assert.equal(JSON.stringify(sent).includes("Mona Trading"), false);
});

test("personal data is taken out, and the person sees that before sending", async () => {
  const { user, drawer } = await open();
  await user.click(within(drawer).getByLabelText(/What happened/));
  await user.paste("Mona mona@example.com 0501234567\n994810221\t404-1234567-7654321\tMona\t50.00");
  const shown = within(drawer).getByText(/This is what we receive/).parentElement!;
  assert.match(shown.textContent ?? "", /Mona \[email removed\] \[number removed\]\n\[table row removed\]/);
  await user.click(screen.getByRole("button", { name: "Send report" }));
  await screen.findByText("Your report was sent");
  assert.equal(sent[0].message, "Mona [email removed] [number removed]\n[table row removed]");
});

test("the email address is asked for only with a tick", async () => {
  const { user, drawer } = await open();
  await user.type(within(drawer).getByLabelText(/What happened/), "Unclear");
  await user.click(within(drawer).getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: "Send report" }));
  await screen.findByText(/We answer to the email address/);
  assert.equal(sent[0].wants_answer, true);
});

test("a failure keeps the text, and the next try has the same reference", async () => {
  const failed: Issue[] = [];
  mocks.report = async (issue) => { failed.push(issue as Issue); throw new Error("The server did not answer."); };
  const { user, drawer } = await open();
  const message = within(drawer).getByLabelText<HTMLTextAreaElement>(/What happened/);
  await user.type(message, "Broken");
  await user.click(screen.getByRole("button", { name: "Send report" }));
  await waitFor(() => assert.match(screen.getByRole("alert").textContent ?? "", /did not answer.*still here/));
  assert.equal(message.value, "Broken");
  await user.click(screen.getByRole("button", { name: "Copy report" }));
  assert.match(await navigator.clipboard.readText(), /^Broken\n\nKind: A figure looks wrong\nPage: \/analytics/);

  // Closed by accident, and opened again
  await user.keyboard("{Escape}");
  await user.click(trigger());
  assert.equal(screen.getByLabelText<HTMLTextAreaElement>(/What happened/).value, "Broken");
  mocks.report = async (issue) => { sent.push(issue as Issue); };
  await user.click(screen.getByRole("button", { name: "Send report" }));
  await screen.findByText("Your report was sent");
  assert.equal(sent[0].reference, failed[0].reference);

  await user.click(screen.getByRole("button", { name: "Report something else" }));
  assert.equal(screen.getByLabelText<HTMLTextAreaElement>(/What happened/).value, "");
});

test("a page address with anything but words in it is left out", async () => {
  mocks.pathname = "/orders/404-1234567-7654321";
  const { user, drawer } = await open();
  await user.type(within(drawer).getByLabelText(/What happened/), "x");
  await user.click(screen.getByRole("button", { name: "Send report" }));
  await screen.findByText("Your report was sent");
  assert.equal(sent[0].page, "/");
});
