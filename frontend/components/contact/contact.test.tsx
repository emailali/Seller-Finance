// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { Lead } from "@/lib/leads";

const mocks = vi.hoisted(() => ({ send: null as unknown as (lead: unknown) => Promise<void>, email: null as string | null }));
vi.mock("@/lib/leads", async (original) => ({
  ...(await original<typeof import("@/lib/leads")>()), sendLead: (lead: unknown) => mocks.send(lead),
}));
vi.mock("@/lib/site", async (original) => ({
  ...(await original<typeof import("@/lib/site")>()), get CONTACT_EMAIL() { return mocks.email; },
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/analytics" }));

import { FiltersProvider } from "@/components/layout/filters-provider";
import { AppContact } from "./app-contact";
import { LeadForm } from "./lead-form";

let sent: Lead[];
beforeEach(() => {
  sent = [];
  mocks.email = null;
  mocks.send = async (lead) => { sent.push(lead as Lead); };
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(cleanup);

async function fill(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Email"), "mona@example.com");
  await user.type(screen.getByLabelText("Name"), " Mona ");
  await user.selectOptions(screen.getByLabelText("Region"), "Sharjah");
}

test("a lead is sent once with what was typed", async () => {
  render(<LeadForm source="welcome" submitLabel="Ask" />);
  const user = userEvent.setup();
  await fill(user);
  await user.click(screen.getByRole("button", { name: "Ask" }));
  await screen.findByText("Your message was sent");
  assert.deepEqual(sent, [{
    name: "Mona", email: "mona@example.com", region: "Sharjah", marketplace: null, notes: "", source: "welcome", website: "",
  }]);
});

test("a failure keeps what was typed, and it can be copied", async () => {
  mocks.send = async () => { throw new Error("The server did not answer, so the message was not sent."); };
  render(<LeadForm source="welcome" submitLabel="Ask" notes="Hello" />);
  const user = userEvent.setup();
  await fill(user);
  await user.click(screen.getByRole("button", { name: "Ask" }));
  await waitFor(() => assert.match(screen.getByRole("alert").textContent ?? "", /did not answer.*still here/));
  assert.equal((screen.getByLabelText("Email") as HTMLInputElement).value, "mona@example.com");
  await user.click(screen.getByRole("button", { name: "Copy message" }));
  const copied = await navigator.clipboard.readText();
  assert.match(copied, /Name: Mona\nEmail: mona@example.com\nRegion: Sharjah/);
  assert.match(copied, /Hello/);
});

test("where copying is blocked, the text is shown instead", async () => {
  render(<LeadForm source="welcome" submitLabel="Ask" notes="Hello" />);
  const user = userEvent.setup();
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("blocked"));
  await user.click(screen.getByRole("button", { name: "Copy message" }));
  assert.match((await screen.findByLabelText<HTMLTextAreaElement>("Copy this text")).value, /Hello/);
});

test("without an address there is no mail link, and with one there is", async () => {
  const open = async () => {
    render(<FiltersProvider><AppContact><button>Contact us</button></AppContact></FiltersProvider>);
    await userEvent.click(screen.getByRole("button", { name: "Contact us" }));
    return within(screen.getByRole("dialog"));
  };
  let drawer = await open();
  assert.equal(drawer.queryByRole("link"), null);
  assert.equal(drawer.queryByRole("button", { name: /mail app/ }), null);
  assert.match(drawer.getByLabelText<HTMLTextAreaElement>(/Message/).value, /^About: Analytics, .*All marketplaces/i);
  assert.doesNotMatch(drawer.getByLabelText<HTMLTextAreaElement>(/Message/).value, /AED/);
  cleanup();
  mocks.email = "hello@example.com";
  drawer = await open();
  assert.equal(drawer.getByRole("link").getAttribute("href"), "mailto:hello@example.com");
  drawer.getByRole("button", { name: "Copy address" });
  drawer.getByRole("button", { name: /mail app/ });
});
