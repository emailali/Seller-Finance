// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, vi } from "vitest";
import { PrivacyDialog } from "./privacy-dialog";

// The dialog only needs a class name from the sidebar.
vi.mock("./sidebar-nav", () => ({ navItemClass: "" }));
afterEach(cleanup);

/** Change this test only together with a backend that enforces file deletion. */
test("raw-file deletion is described as a plan, and the retention warning stays", async () => {
  render(<PrivacyDialog />);
  await userEvent.click(screen.getByRole("button", { name: /Privacy/ }));
  const raw = (await screen.findByText("Planned: raw files")).parentElement?.textContent ?? "";
  assert.match(raw, /We plan to/);
  assert.match(raw, /not in place today/);
  const tax = screen.getByText("Keep your tax records").parentElement?.textContent ?? "";
  assert.match(tax, /5 years for VAT/);
  assert.match(tax, /7 years for Corporate Tax/);
});
