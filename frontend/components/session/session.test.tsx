// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterEach, beforeEach, test, vi } from "vitest";

// Before the imports below, because lib/api.ts chooses the backend when it loads.
vi.hoisted(() => {
  process.env.NEXT_PUBLIC_API_BASE_URL = "https://api.test";
});
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

import { Overview } from "@/components/dashboard/overview";
import { SidebarLayout } from "@/components/layout/sidebar-layout";
import { Providers } from "@/components/providers";
import { todayInUae } from "@/lib/period";
import type { Organization } from "@/lib/types";

const A: Organization = { id: "org-a", name: "Alpha Trading", role: "owner" };
const B: Organization = { id: "org-b", name: "Beta Stores", role: "viewer" };

/** A small server with one browser session. Each organization has one expense that names it. */
class Server {
  organizations = [A];
  session: { active: string | null; token: string } | null = null;
  down = false;
  refuseOpening = false;
  created: { organization: string | null; key: string | null; csrf: string | null; body: Record<string, unknown> }[] = [];
  private logins = 0;

  signIn(active: string | null = this.organizations.length === 1 ? this.organizations[0].id : null) {
    this.session = { active, token: `token-${++this.logins}` };
  }

  me() {
    return {
      user: { id: "user-1" }, organizations: this.organizations,
      active_organization_id: this.organizations.some(({ id }) => id === this.session!.active) ? this.session!.active : null, csrf_token: this.session!.token,
    };
  }

  fetch = async (url: string | URL | Request, options: RequestInit = {}): Promise<Response> => {
    if (this.down) throw new TypeError("Failed to fetch");
    const call = `${options.method} ${new URL(String(url)).pathname}`;
    const headers = new Headers(options.headers);
    const body = options.body ? JSON.parse(options.body as string) : null;
    const json = (status: number, value: unknown) => new Response(JSON.stringify(value), { status });

    if (call === "POST /v1/auth/login") {
      if (body.password !== "correct") return json(401, { detail: "The email or password is not correct." });
      this.signIn();
      return json(200, this.me());
    }
    if (!this.session) return json(401, { detail: "Please sign in." });
    if (options.method !== "GET" && headers.get("X-CSRF-Token") !== this.session.token)
      return json(403, { detail: "Your page is out of date. Reload it and try again." });

    if (call === "GET /v1/auth/me") return json(200, this.me());
    if (call === "PUT /v1/auth/organization") {
      this.session.active = body.organization_id;
      return json(200, this.me());
    }
    if (call === "POST /v1/auth/logout") {
      this.session = null;
      return new Response(null, { status: 204 });
    }
    if (call === "POST /v1/auth/organization") {
      if (this.refuseOpening) return json(503, { detail: "The database did not answer in time." });
      this.organizations = [{ id: "own", name: "My workspace", role: "owner" }];
      this.session.active = "own";
      return json(200, this.me());
    }
    if (call === "PUT /v1/organization") {
      if (body.name === "refused") return json(422, { detail: "Name cannot be saved." });
      this.organizations = this.organizations.map((one) => (one.id === this.session!.active ? { ...one, name: body.name } : one));
      return new Response(null, { status: 204 });
    }
    const saved = {
      id: "e1", amount: "10.00", vat_amount: null, date: todayInUae(), category: "Rent", note: "",
      treatment: "operating", currency: "AED", created_at: "", is_sample: false, reversal_of: null, is_scheduled: false, version: 1,
      description: `Rent of ${this.session.active}`,
    };
    if (call === "GET /v1/currencies")
      return json(200, { current: "AED", saved: [{ currency: "AED", reports: 0, expenses: 1 }] });
    if (call === "GET /v1/expenses")
      return json(200, { currency: "AED", expenses: [saved], totals: {
        actual_operating_total: "10.00", actual_excluded_inventory_total: "0.00",
        upcoming_operating_total: "0.00", upcoming_excluded_inventory_total: "0.00",
      } });
    if (call === "POST /v1/expenses") {
      this.created.push({
        organization: this.session.active, key: headers.get("Idempotency-Key"),
        csrf: headers.get("X-CSRF-Token"), body,
      });
      return json(201, { ...saved, ...body });
    }
    return json(404, { detail: "Not Found" });
  };
}

let server: Server;
beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  server = new Server();
  vi.stubGlobal("fetch", server.fetch);
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollIntoView = () => {};
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function open() {
  render(<Providers><SidebarLayout><Overview /></SidebarLayout></Providers>);
  return userEvent.setup();
}
type User = ReturnType<typeof userEvent.setup>;

async function signIn(user: User, password = "correct") {
  await user.type(await screen.findByLabelText("Email"), "a@example.com");
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}
const workspace = (name: string) => screen.findByRole("button", { name });
async function openDrawer(user: User) {
  await user.click(document.getElementById("open-expense-calculator")!);
  return within(await screen.findByRole("dialog"));
}

test("nothing of the app shows before sign-in, and a wrong password stays on the form", async () => {
  const user = open();
  await signIn(user, "wrong");
  await screen.findByText("The email or password is not correct.");
  assert.ok(!screen.queryByRole("navigation"));
  assert.ok(!screen.queryByRole("button", { name: /Report an issue/ }));
  assert.equal((screen.getByLabelText("Password") as HTMLInputElement).value, "");
  assert.equal((screen.getByLabelText("Email") as HTMLInputElement).value, "a@example.com");
  await user.type(screen.getByLabelText("Password"), "correct");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await workspace("Alpha Trading");
  const footer = within(screen.getByRole("contentinfo"));
  assert.ok(footer.getByRole("button", { name: "Report an issue with this page" }));
  assert.ok(!screen.queryByText("Sample data"));
});

test("a page load restores the session, and changes work without a new sign-in", async () => {
  server.signIn();
  const user = open();
  await workspace("Alpha Trading");
  const drawer = await openDrawer(user);
  await user.type(drawer.getByLabelText("Amount (AED)"), "50");
  await user.type(drawer.getByLabelText("What was it for?"), "Tape");
  await user.click(drawer.getByRole("button", { name: "Add expense" }));
  await waitFor(() => assert.equal(server.created.length, 1));
  assert.equal(server.created[0].csrf, "token-1");
});

test("a session that ends while saving asks to sign in, and keeps the entry and its key", async () => {
  server.signIn();
  const user = open();
  await workspace("Alpha Trading");
  let drawer = await openDrawer(user);
  await user.type(drawer.getByLabelText("Amount (AED)"), "50");
  await user.type(drawer.getByLabelText("What was it for?"), "Tape");
  server.session = null;
  await user.click(drawer.getByRole("button", { name: "Add expense" }));

  await screen.findByText("Please sign in again");
  assert.ok(!screen.queryByText(/Rent of/));
  assert.ok(!screen.queryByRole("dialog"));
  await signIn(user);
  await workspace("Alpha Trading");
  drawer = await openDrawer(user);
  assert.equal((drawer.getByLabelText("What was it for?") as HTMLInputElement).value, "Tape");
  await user.click(drawer.getByRole("button", { name: "Add expense" }));
  await waitFor(() => assert.equal(server.created.length, 1));
  assert.equal(server.created[0].csrf, "token-2");
  assert.equal(server.created[0].body.description, "Tape");
});

test("a person in two organizations chooses one, and switching drops the data of the other", async () => {
  server.organizations = [A, B];
  const user = open();
  await signIn(user);
  await screen.findByText("Choose a workspace");
  await user.click(screen.getByRole("button", { name: /Alpha Trading/ }));
  await workspace("Alpha Trading");
  let drawer = await openDrawer(user);
  await user.type(drawer.getByLabelText("What was it for?"), "Private to Alpha");
  await drawer.findByText("Rent of org-a");
  await user.click(drawer.getByRole("button", { name: "Close Expense Calculator" }));
  await waitFor(() => assert.ok(!screen.queryByRole("dialog")));

  await user.click(await workspace("Alpha Trading"));
  await user.click(await screen.findByRole("menuitem", { name: /Switch to Beta Stores/ }));
  await workspace("Beta Stores");
  drawer = await openDrawer(user);
  await drawer.findByText("Rent of org-b");
  assert.ok(!screen.queryByText("Rent of org-a"));
  // Beta is viewed read only.
  drawer.getByText(/can view expenses but not change them/);
  assert.ok(!drawer.queryByLabelText("Amount (AED)"));
  assert.ok(!drawer.queryByRole("button", { name: /^Actions for/ }));
});

test("another tab that switches the organization moves this one too", async () => {
  server.organizations = [A, B];
  server.signIn(A.id);
  open();
  await workspace("Alpha Trading");
  server.session!.active = B.id;
  const otherTab = new BroadcastChannel("ledgerpulse.session");
  otherTab.postMessage("changed");
  await workspace("Beta Stores");
  otherTab.close();
});

test("signing out forgets a half-typed entry", async () => {
  server.signIn();
  const user = open();
  await workspace("Alpha Trading");
  let drawer = await openDrawer(user);
  await user.type(drawer.getByLabelText("What was it for?"), "Secret");
  await user.click(drawer.getByRole("button", { name: "Close Expense Calculator" }));
  await waitFor(() => assert.ok(!screen.queryByRole("dialog")));
  await user.click(await workspace("Alpha Trading"));
  await user.click(await screen.findByRole("menuitem", { name: "Sign out" }));
  await screen.findByText("Accounts are by invitation only.");
  assert.equal(server.session, null);
  await signIn(user);
  await workspace("Alpha Trading");
  drawer = await openDrawer(user);
  assert.equal((drawer.getByLabelText("What was it for?") as HTMLInputElement).value, "");
});

test("a sign-out that did not reach the server is not shown as done", async () => {
  server.signIn();
  const user = open();
  await user.click(await workspace("Alpha Trading"));
  server.down = true;
  await user.click(await screen.findByRole("menuitem", { name: "Sign out" }));
  await screen.findByText(/did not answer/);
  await workspace("Alpha Trading");
});

test("a server that is down is explained, and trying again goes on", async () => {
  server.signIn();
  server.down = true;
  const user = open();
  await screen.findByText(/did not answer/);
  server.down = false;
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await workspace("Alpha Trading");
});

test("a session without a workspace gets one of its own, and a failure can be tried again", async () => {
  server.organizations = [];
  server.signIn(null);
  server.refuseOpening = true;
  const user = open();
  await screen.findByText(/did not answer in time/);
  server.refuseOpening = false;
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await workspace("My workspace");
  assert.equal(server.session!.active, "own", "the server knows too, so every page has figures");
});

test("an owner renames the workspace, and a refused name stays in the field", async () => {
  server.signIn();
  const user = open();
  await user.click(await workspace("Alpha Trading"));
  await user.click(await screen.findByRole("menuitem", { name: "Rename workspace" }));
  const field = await screen.findByLabelText<HTMLInputElement>("Name of the workspace");
  assert.equal(field.value, "Alpha Trading");
  await user.clear(field);
  await user.type(field, "refused");
  await user.click(screen.getByRole("button", { name: "Save name" }));
  await screen.findByText(/Name cannot be saved/);
  assert.equal(field.value, "refused");
  await user.clear(field);
  await user.type(field, "Mona Trading");
  await user.click(screen.getByRole("button", { name: "Save name" }));
  await workspace("Mona Trading");
  assert.equal(screen.queryByRole("dialog"), null);
});

test("only an owner is offered to rename", async () => {
  server.organizations = [{ ...A, role: "accountant" }];
  server.signIn();
  const user = open();
  await user.click(await workspace("Alpha Trading"));
  await screen.findByRole("menuitem", { name: "Team members" });
  assert.equal(screen.queryByRole("menuitem", { name: "Rename workspace" }), null);
});

test("someone who was removed from the workspace they used goes on in the only one left", async () => {
  server.organizations = [B];
  server.signIn("org-that-removed-them");
  open();
  await workspace("Beta Stores");
});

test("without reports the Overview shows real expenses and no other figure", async () => {
  server.signIn();
  open();
  await screen.findByText("Sales and payout figures are in Analytics");
  await screen.findByText("10.00");
  assert.ok(!screen.queryByText("Net Sales (Ex-VAT)"));
});
