// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, vi } from "vitest";
import AppError from "@/app/(app)/error";
import PageError from "@/app/error";
import NotFound from "@/app/not-found";

afterEach(cleanup);

test("an unknown address names the product and leads on", () => {
  render(<NotFound />);
  screen.getByText("LedgerPulse");
  assert.equal(screen.getByRole("link", { name: "Go to the front page" }).getAttribute("href"), "/");
  assert.equal(screen.getByRole("link", { name: "Read the guides" }).getAttribute("href"), "/guides");
});

test.each([["in the app", AppError], ["outside it", PageError]])("a page that breaks %s says so and can be tried again", async (_, Page) => {
  const reset = vi.fn();
  render(<Page error={new Error("secret detail")} reset={reset} />);
  assert.doesNotMatch(screen.getByRole("alert").textContent!, /secret detail/);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  assert.equal(reset.mock.calls.length, 1);
});
