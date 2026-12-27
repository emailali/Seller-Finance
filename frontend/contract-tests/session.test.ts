import assert from "node:assert/strict";
import { test } from "vitest";
import { checkMe } from "@/lib/contract";
import { API_URL, Browser, checkError, join, newEmail, newOrganization, newOwner, ORIGIN, PASSWORD } from "./browser";

const ME = ["active_organization_id", "csrf_token", "organizations", "user"];

test("sign-in, page load and sign-out", async () => {
  const person = new Browser();
  assert.equal(await person.run((api) => api.me()), null, "401 means nobody is signed in");
  checkError(person.last, 401, /sign in/i);

  const signedIn = await person.signIn(newEmail());
  assert.deepEqual(Object.keys(signedIn).sort(), ME);
  const [own] = signedIn.organizations;
  assert.deepEqual([signedIn.organizations.length, own.name, own.role], [1, "My workspace", "owner"]);
  assert.equal(signedIn.active_organization_id, own.id, "nobody is signed in with nowhere to go");
  const cookie = person.last.headers.getSetCookie();
  assert.equal(cookie.length, 1);
  assert.match(cookie[0], /^__Host-session=[^;]+; HttpOnly; Max-Age=43200; Path=\/; SameSite=lax; Secure$/);
  assert.ok(!person.last.text.includes(cookie[0].split(/[=;]/)[1]), "the session token stays out of the body");

  assert.deepEqual(await person.run((api) => api.me()), signedIn);
  await person.run((api) => api.signOut());
  assert.deepEqual([person.last.status, person.last.text], [204, ""]);
  assert.equal(await person.run((api) => api.me()), null);
});

test("a session that ended on the server reaches the client's listener", async () => {
  const laptop = new Browser();
  const email = newEmail();
  await laptop.signIn(email);
  let ended = 0;
  laptop.api.onSessionEnded(() => { ended++; });
  const phone = new Browser();
  await phone.signIn(email);
  assert.equal((await phone.raw("POST", "/v1/auth/logout-everywhere")).status, 204);
  await laptop.refused(401, /sign in/i, (api) => api.listExpenses());
  assert.equal(ended, 1);
});

test("a wrong password and an invalid address", async () => {
  const person = new Browser();
  await person.refused(401, /email or password is not correct/, (api) => api.signIn(newEmail(), "wrong"));
  await person.refused(422, /^Email must be an email address/, (api) => api.signIn("nobody", "wrong"));
});

test("too many wrong passwords", async () => {
  const person = new Browser();
  const email = newEmail();
  for (let attempt = 0; attempt < 5; attempt++)
    await person.refused(401, /not correct/, (api) => api.signIn(email, "wrong"));
  const refusal = await person.refused(429, /^Too many sign-in attempts\. Please try again in 15 minutes\.$/, (api) =>
    api.signIn(email, PASSWORD));
  assert.match(refusal.headers.get("retry-after") ?? "", /^\d+$/);
});

test("choosing between organizations", async () => {
  const person = new Browser();
  const email = newEmail();
  await newOrganization("Alpha", email);
  await newOrganization("Beta", email);
  assert.equal((await person.signIn(email)).active_organization_id, null, "the person chooses");
  const me = await person.run((api) => api.me());
  assert.deepEqual(me?.organizations.map(({ name, role }) => [name, role]), [["Alpha", "owner"], ["Beta", "owner"]]);
  assert.deepEqual(Object.keys(me!.organizations[0]).sort(), ["id", "name", "role"]);

  const [alpha] = me!.organizations;
  const chosen = await person.run((api) => api.chooseOrganization(alpha.id));
  assert.equal(chosen.active_organization_id, alpha.id);
  assert.equal(chosen.csrf_token, me!.csrf_token, "the other tabs of this browser keep working");

  const strangers = await (await newOwner("Gamma")).run((api) => api.me());
  await person.refused(404, /not found/, (api) => api.chooseOrganization(strangers!.active_organization_id!));
});

test("no organization chosen", async () => {
  const person = new Browser();
  const email = newEmail();
  await newOrganization("Alpha", email);
  await newOrganization("Beta", email);
  await person.signIn(email);
  await person.refused(409, /Choose an organization/, (api) => api.listExpenses());
});

test("every role has a name that the frontend knows", async () => {
  const owner = await newOwner();
  for (const role of ["owner", "accountant", "viewer"]) {
    const me = checkMe((await (await join(owner, role)).raw("GET", "/v1/auth/me", undefined)).json);
    assert.equal(me.organizations[0].role, role);
  }
});

test("a wrong CSRF token, another origin and a form post are refused", async () => {
  const owner = await newOwner();
  const path = "/v1/auth/logout";
  checkError(await owner.raw("POST", path, undefined, { "X-CSRF-Token": "old" }), 403, /Reload/);
  checkError(await owner.raw("POST", path, "a=1", { "Content-Type": "application/x-www-form-urlencoded" }), 415, /JSON/);
  const elsewhere = await fetch(`${API_URL}${path}`, { method: "POST", headers: { Origin: "https://evil.example" } });
  assert.equal(elsewhere.status, 403);
  assert.deepEqual(Object.keys(await elsewhere.json()), ["detail"]);
  assert.ok(await owner.run((api) => api.me()), "still signed in");
});

test("the browser may send every header and method that the client uses", async () => {
  for (const method of ["GET", "POST", "PUT", "DELETE"]) {
    const preflight = await fetch(`${API_URL}/v1/expenses`, {
      method: "OPTIONS",
      headers: {
        Origin: ORIGIN, "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": "content-type,idempotency-key,x-csrf-token",
      },
    });
    assert.equal(preflight.status, 200, method);
    assert.equal(preflight.headers.get("access-control-allow-origin"), ORIGIN);
    assert.equal(preflight.headers.get("access-control-allow-credentials"), "true");
  }
});
