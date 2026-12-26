import assert from "node:assert/strict";
import { test } from "vitest";
import { API_URL, Browser, join, newEmail, newOwner } from "./browser";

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

/** The administrator's part and the email are done by hand here. Everything the invited person does is real. */
test("from an invitation to working in the workspace, in one go", async () => {
  const owner = await newOwner();
  const email = newEmail();
  const { user_id } = await owner.run((api) => api.addMember(email, "accountant"));
  const token = await (await fetch(`${API_URL}/test/link?email=${encodeURIComponent(email)}`)).text();
  const person = new Browser();
  const saved = await person.run((api) => api.setPassword(token, "a much longer password"));
  assert.equal(saved.other_devices_signed_out, true);
  assert.equal(saved.me?.user.id, user_id);
  const me = await person.run((api) => api.me());
  assert.deepEqual(me, saved.me);
  assert.equal(me?.active_organization_id, me?.organizations[0].id);
  assert.equal((await person.run((api) => api.members())).length, 2);
  const account = await person.run((api) => api.addMarketplaceAccount("noon", "First account"));
  assert.ok(account.id, "the CSRF token of the new session works for a change");
  await person.refused(410, /used already or is too old/, (api) => api.setPassword(token, "a much longer password"));
  await owner.refused(503, /Emails cannot be sent/, (api) => api.inviteAgain(user_id));
});

test("someone without a workspace asks for one, and is in once an owner added them", async () => {
  const email = newEmail();
  const person = new Browser();
  assert.deepEqual((await person.signIn(email)).organizations, []);
  await person.refused(503, /^Your request was not sent: email is not set up/, (api) => api.requestOrganization("Mona Trading"));
  await person.refused(422, /^Name/, (api) => api.requestOrganization(" "));
  const owner = await newOwner();
  await owner.run((api) => api.addMember(email, "viewer"));
  const me = await person.run((api) => api.me());
  assert.deepEqual([me?.organizations.length, me?.active_organization_id], [1, null]);
  await person.run((api) => api.chooseOrganization(me!.organizations[0].id));
  assert.equal((await person.run((api) => api.members())).length, 2);
  await person.refused(409, /already have a workspace/, (api) => api.requestOrganization("Mona Trading"));
});
