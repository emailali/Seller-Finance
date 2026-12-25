// @vitest-environment jsdom
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, vi } from "vitest";
import Page from "@/app/(public)/welcome/page";
import { sumAmounts } from "@/lib/money";
import { SAMPLE, sampleRows } from "@/lib/sample";
import { publicAddress } from "@/lib/site";
import { FAQ } from "./faq";

vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
afterEach(cleanup);

test("the ledger at the top adds up to what the bank got", () => {
  render(<Page />);
  const tape = within(screen.getByText("One statement, two weeks").closest("figure")!);
  const values = [...tape.getByText("Products sold").closest("dl")!.querySelectorAll("data")].map((one) => one.value);
  const [sold, vat, commission, fulfilment, refunds, explained, held, missing, paid] = values;
  assert.equal(sumAmounts([sold, vat, commission, fulfilment, refunds]), explained);
  assert.equal(sumAmounts([explained, held, missing]), paid);
  assert.equal(paid, "328.50");
  tape.getByText("Invented data");
});

test("each view points at the rows it is about", async () => {
  const { container } = render(<Page />);
  const lit = () => [...container.querySelectorAll("tr[data-lit]")].map((row) => row.querySelector("td")!.textContent);
  assert.deepEqual(lit(), ["5", "6", "8", "9", "12", "13", "16"], "with the commission that came back");
  await userEvent.click(screen.getByRole("radio", { name: "Held rows" }));
  assert.deepEqual(lit(), SAMPLE.held.map((row) => String(row.row_number)));
  await userEvent.click(screen.getByRole("radio", { name: "VAT range" }));
  assert.deepEqual(lit(), ["4", "7", "11", "15"]);
});

test("the rows on the page are the ones of the file", () => {
  const rows = sampleRows(readFileSync("public/sample-amazon-settlement.csv", "utf8"));
  assert.equal(rows.length, SAMPLE.rows.read);
  assert.deepEqual(rows.at(-1), { number: 18, kind: "other-transaction", label: "Storage Fee", product: "", amount: "see note" });
});

/** Change this only together with the security gate, or when the owner sends prices. */
test("the page promises nothing that is not true yet", () => {
  const { container } = render(<Page />);
  container.querySelector("script")!.remove();
  const text = container.textContent ?? "";
  assert.match(text, /Only invented data is in the app today/);
  assert.match(text, /From that day we plan to hold your real files to the same 24-hour limit/);
  assert.match(text, /at least 5 years for VAT and 7 years for Corporate Tax/);
  assert.match(text, /Final packaging and billing are confirmed on request/);
  assert.match(text, /not part of, or endorsed by, Amazon or Noon/);
  for (const line of ["Cheaper than one missed Amazon.ae fee", "Less than a single bad Noon payout", "Pays for itself the first time it catches a leak"])
    assert.ok(text.includes(line));
  const pricing = container.querySelector("#pricing")!.textContent ?? "";
  assert.doesNotMatch(pricing, /\d|AED/, "no price is made up");
  assert.doesNotMatch(text, /verified|guarantee|@/i);
});

test("search engines read the same answers as people", () => {
  const { container } = render(<Page />);
  const data = JSON.parse(container.querySelector('script[type="application/ld+json"]')!.textContent!);
  assert.deepEqual(data.mainEntity.map((one: { name: string }) => one.name), FAQ.map(({ q }) => q));
  for (const { a } of FAQ) screen.getByText(a);
});

test("a personal mailbox is never published", () => {
  assert.equal(publicAddress(undefined), null);
  assert.equal(publicAddress("  "), null);
  assert.equal(publicAddress("someone@gmail.com"), null);
  assert.equal(publicAddress("Someone@Yahoo.co.uk"), null);
  assert.equal(publicAddress("a@b.com?bcc=c@d.com"), null);
  assert.equal(publicAddress(" hello@ledgerpulse.org "), "hello@ledgerpulse.org");
});
