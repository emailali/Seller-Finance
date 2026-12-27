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

/** What an invitation from the Supabase dashboard comes to: an account that nobody added anywhere. */
test("an account that was added nowhere: password, own workspace, sign out, sign in again, no way into another shop", async () => {
  const stranger = await newOwner("Gamma");
  const theirs = (await stranger.run((api) => api.me()))!.active_organization_id!;
  const email = newEmail();
  const token = await (await fetch(`${API_URL}/test/link?email=${encodeURIComponent(email)}`)).text();
  const person = new Browser();
  const { me } = await person.run((api) => api.setPassword(token, "a much longer password"));
  assert.deepEqual(me!.organizations.map(({ name, role }) => [name, role]), [["My workspace", "owner"]]);
  const own = me!.active_organization_id!;
  await person.run((api) => api.renameOrganization("  Mona   Trading "));
  await person.run((api) => api.addMarketplaceAccount("amazon_ae", "First account"));
  await person.run((api) => api.signOut());
  assert.equal(await person.run((api) => api.me()), null);

  const again = await person.signIn(email);
  assert.deepEqual([again.active_organization_id, again.organizations], [own, [{ id: own, name: "Mona Trading", role: "owner" }]]);
  assert.equal((await person.run((api) => api.listMarketplaceAccounts())).length, 1);
  assert.deepEqual(await person.run((api) => api.openOrganization()), again, "asking for one again changes nothing");
  await person.refused(404, /not found/, (api) => api.chooseOrganization(theirs));
  assert.deepEqual(await stranger.run((api) => api.listMarketplaceAccounts()), []);
  await person.refused(422, /^Name/, (api) => api.renameOrganization(" "));
  await (await join(stranger, "viewer")).refused(403, /Your role can view/, (api) => api.renameOrganization("Mine"));
});
