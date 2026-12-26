// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { AddedMember, TeamMember } from "@/lib/types";

const mocks = vi.hoisted(() => ({ team: [] as unknown[], role: "owner", invitation: null as unknown, refuse: null as Error | null, again: [] as string[] }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  teamApi: {
    members: async () => [...mocks.team],
    addMember: async (email: string, role: string) => {
      if (mocks.refuse) throw mocks.refuse;
      const member = { user_id: email, email, role, added_at: "", pending: mocks.invitation === "link" };
      mocks.team.push(member);
      return { ...member, invitation: mocks.invitation } as AddedMember;
    },
    inviteAgain: async (id: string) => { if (mocks.refuse) throw mocks.refuse; mocks.again.push(id); },
    removeMember: async (id: string) => { mocks.team = (mocks.team as TeamMember[]).filter((one) => one.user_id !== id); },
  },
}));
vi.mock("@/components/session/session-provider", () => ({
  useSession: () => ({ userId: "me", organization: { id: "o", name: "Alpha", role: mocks.role } }),
}));
import { TeamDialog } from "./team-dialog";

beforeEach(() => {
  mocks.team = [
    { user_id: "me", email: "me@example.com", role: "owner", added_at: "", pending: false },
    { user_id: "u2", email: null, role: "viewer", added_at: "", pending: false },
  ];
  Object.assign(mocks, { role: "owner", invitation: null, refuse: null, again: [] });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(cleanup);
const open = () => { render(<TeamDialog open onOpenChange={() => {}} />); return userEvent.setup(); };

test("others see the list and can change nothing", async () => {
  mocks.role = "accountant";
  open();
  await screen.findByText("me@example.com (you)");
  assert.ok(screen.getByText("Email not available right now"));
  assert.equal(screen.queryByRole("button", { name: /Remove|Add/ }), null);
});

test.each([
  ["link", /We emailed them a link/], ["notice", /They have an account, so we emailed/], ["not_sent", /email did not go out.*Forgot your password/], [null, /sends no emails/],
])("adding someone says what happened to the invitation: %s", async (invitation, expected) => {
  mocks.invitation = invitation;
  const user = open();
  await user.type(await screen.findByLabelText("Email of the person to add"), "new@example.com");
  await user.selectOptions(screen.getByLabelText("Role"), "viewer");
  await user.click(screen.getByRole("button", { name: "Add person" }));
  await screen.findByText(expected);
  assert.ok(within(screen.getByRole("list")).getByText("new@example.com"));
  assert.equal((mocks.team.at(-1) as TeamMember).role, "viewer");
});

test("a refusal keeps the address", async () => {
  mocks.refuse = new Error("This person is already a member.");
  const user = open();
  await user.type(await screen.findByLabelText("Email of the person to add"), "me@example.com");
  await user.click(screen.getByRole("button", { name: "Add person" }));
  await waitFor(() => assert.match(screen.getByRole("alert").textContent ?? "", /already a member/));
  assert.equal(screen.getByLabelText<HTMLInputElement>("Email of the person to add").value, "me@example.com");
});

test("removing takes a second click, and nobody can remove themselves here", async () => {
  const user = open();
  await screen.findByRole("list");
  assert.equal(screen.getAllByRole("button", { name: /^Remove/ }).length, 1);
  await user.click(screen.getByRole("button", { name: "Remove Email not available right now" }));
  assert.equal(mocks.team.length, 2);
  await user.click(screen.getByRole("button", { name: /^Remove .* now$/ }));
  await screen.findByText(/was removed and signed out/);
  assert.equal(mocks.team.length, 1);
});

test("someone without a password is marked, and an owner can send them a new link", async () => {
  mocks.team.push({ user_id: "u3", email: "late@example.com", role: "viewer", added_at: "", pending: true });
  const user = open();
  await screen.findByText(/has not chosen a password yet/);
  assert.equal(screen.getAllByRole("button", { name: /new link/ }).length, 1);
  await user.click(screen.getByRole("button", { name: "Send late@example.com a new link" }));
  await screen.findByText(/We emailed late@example.com a new link/);
  assert.deepEqual(mocks.again, ["u3"]);
  mocks.refuse = new Error("Too many invitations in one hour.");
  await user.click(screen.getByRole("button", { name: "Send late@example.com a new link" }));
  await waitFor(() => assert.match(screen.getByRole("alert").textContent ?? "", /Too many invitations/));
});

test("others see who has no password yet and cannot send a link", async () => {
  mocks.role = "viewer";
  mocks.team.push({ user_id: "u3", email: "late@example.com", role: "viewer", added_at: "", pending: true });
  open();
  await screen.findByText(/has not chosen a password yet/);
  assert.equal(screen.queryByRole("button", { name: /new link/ }), null);
});
