// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, test, vi } from "vitest";

const mocks = vi.hoisted(() => ({ path: "/" }));
vi.mock("next/navigation", () => ({ usePathname: () => mocks.path }));
vi.mock("@/components/expenses/expense-provider", () => ({ useExpenses: () => ({ drawerOpen: false, openDrawer: () => {} }) }));
vi.mock("@/components/session/session-provider", () => ({ useSession: () => null }));

import { NAV_LINKS } from "@/lib/navigation";
import { FiltersProvider } from "./filters-provider";
import { Header } from "./header";

vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
afterEach(cleanup);

test("every page has its dates and marketplace above it, except the uploads, which are never filtered", () => {
  for (const { href, title } of NAV_LINKS) {
    mocks.path = href;
    render(<FiltersProvider><Header onOpenMenu={() => {}} /></FiltersProvider>);
    screen.getByRole("heading", { level: 1, name: title });
    assert.equal(screen.queryByText("Last 90 Days") !== null, href !== "/uploads", href);
    cleanup();
  }
});
