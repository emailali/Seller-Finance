import assert from "node:assert/strict";
import { test } from "vitest";
import { Browser, join, newEmail, newOwner } from "./browser";

test("an owner adds and removes people, and everyone sees the list", async () => {
  const owner = await newOwner();
  const email = newEmail();
  const added = await owner.run((api) => api.addMember(email, "accountant"));
  assert.deepEqual([added.email, added.role, added.invitation], [email, "accountant", null]);
  const viewer = await join(owner, "viewer");
  const list = await viewer.run((api) => api.members());
  assert.deepEqual(list.map(({ role }) => role), ["owner", "accountant", "viewer"]);
  await viewer.refused(403, /Your role can view/, (api) => api.addMember(newEmail(), "owner"));
  await viewer.refused(403, /Your role can view/, (api) => api.removeMember(added.user_id));
  await owner.refused(409, /already a member/, (api) => api.addMember(email, "viewer"));
  await owner.run((api) => api.removeMember(added.user_id));
  assert.equal((await owner.run((api) => api.members())).length, 2);
});

/** This server has no mail service, and the page must say so instead of promising a link. */
test("a link that cannot be sent, a link that is not one, and a short password", async () => {
  const person = new Browser();
  await person.refused(503, /^Emails cannot be sent right now/, (api) => api.requestPasswordLink(newEmail()));
  await person.refused(422, /^Email must be an email address/, (api) => api.requestPasswordLink("nobody"));
  await person.refused(410, /used already or is too old/, (api) => api.setPassword("0".repeat(56), "a much longer password"));
  await person.refused(422, /^Password needs at least 12 characters/, (api) => api.setPassword("0".repeat(56), "short"));
});
