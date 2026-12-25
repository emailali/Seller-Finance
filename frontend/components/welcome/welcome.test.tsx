// @vitest-environment jsdom
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, vi } from "vitest";
import Layout from "@/app/(public)/layout";
import Page from "@/app/(public)/welcome/page";
import { sumAmounts } from "@/lib/money";
import { SAMPLE, sampleRows } from "@/lib/sample";
import { publicAddress } from "@/lib/site";
import { FAQ } from "./faq";

vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
afterEach(cleanup);

test("the ledger at the top adds up to what the bank got", () => {
  render(<Layout><Page /></Layout>);
  const tape = within(screen.getByText("One statement, two weeks").closest("figure")!);
  const values = [...tape.getByText("Products sold").closest("dl")!.querySelectorAll("data")].map((one) => one.value);
  const [sold, vat, commission, fulfilment, refunds, explained, held, missing, paid] = values;
  assert.equal(sumAmounts([sold, vat, commission, fulfilment, refunds]), explained);
  assert.equal(sumAmounts([explained, held, missing]), paid);
  assert.equal(paid, "328.50");
});

test("each view points at the rows it is about", async () => {
  const { container } = render(<Layout><Page /></Layout>);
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

/** The owner chose what the page leaves out (D25). What it says about files stays a plan until the security gate. */
test("the page promises nothing that is not true yet", () => {
  const { container } = render(<Layout><Page /></Layout>);
  container.querySelector("script")!.remove();
  const text = container.textContent ?? "";
  assert.match(text, /Before your first real file/);
  assert.match(text, /We plan to hold your real files to the same 24-hour limit/);
  assert.ok(text.includes("Tailored to your store volume — lock in your founding rate before anything is billed."));
  assert.doesNotMatch(text, /all invented|Invented examples|Only invented data|Keep your original files|Final packaging/);
  assert.match(text, /not part of, or endorsed by, Amazon or Noon/);
  for (const line of ["Cheaper than one missed Amazon.ae fee", "Less than a single bad Noon payout", "Pays for itself the first time it catches a leak"])
    assert.ok(text.includes(line));
  assert.equal(screen.getAllByText("Example").length, 3, "no example passes for the case of a real seller");
  const pricing = container.querySelector("#pricing")!.textContent ?? "";
  assert.doesNotMatch(pricing, /\d|AED/, "no price is made up");
  assert.doesNotMatch(text, /verified|guarantee|@/i);
  // Whoever runs the database can read what is saved in it, so the page must not say otherwise.
  assert.match(text, /No other seller can see your reports/);
  assert.doesNotMatch(text, /(not even|nor) we\b|we (can ?not|can.t|never) (see|read|access|open)|only you can|end-to-end/i);
});

test("search engines read the same answers as people", () => {
  const { container } = render(<Layout><Page /></Layout>);
  const data = JSON.parse(container.querySelector('script[type="application/ld+json"]')!.textContent!);
  const questions = data["@graph"].find((one: { "@type": string }) => one["@type"] === "FAQPage");
  assert.deepEqual(questions.mainEntity.map((one: { name: string }) => one.name), FAQ.map(({ q }) => q));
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
