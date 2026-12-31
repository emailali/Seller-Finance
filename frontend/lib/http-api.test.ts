import assert from "node:assert/strict";
import { afterEach, beforeEach, test, vi } from "vitest";
import { ApiError, createHttpApi } from "./api";
import type { ExpenseInput } from "./types";

const input: ExpenseInput = {
  amount: "105.00", vat_amount: "5.00", description: "Rent", date: "2026-12-01", category: "Rent", note: "",
  treatment: "operating", currency: "GBP",
};
const saved = {
  ...input, id: "e 1", created_at: "", is_sample: false, reversal_of: null, is_scheduled: false, version: 1,
};
const me = (csrf_token: string) => ({ user: { id: "u" }, organizations: [], active_organization_id: null, csrf_token });

const fetchMock = vi.fn<typeof fetch>();
const answer = (status: number, body?: unknown) =>
  fetchMock.mockResolvedValueOnce(new Response(body === undefined ? null : JSON.stringify(body), { status }));
function sent(call = fetchMock.mock.calls.length - 1) {
  const [url, options] = fetchMock.mock.calls[call];
  return {
    call: `${options?.method} ${String(url).replace("https://api.test", "")}`,
    headers: options?.headers as Record<string, string>,
    body: options?.body ? JSON.parse(options.body as string) : undefined,
    credentials: options?.credentials,
  };
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

async function signedIn() {
  const client = createHttpApi("https://api.test/");
  answer(200, me("token-1"));
  await client.signIn("a@example.com", "secret");
  return client;
}

test("signing in sends the details once and no CSRF token", async () => {
  await signedIn();
  assert.deepEqual(sent(), {
    call: "POST /v1/auth/login", headers: { "Content-Type": "application/json" },
    body: { email: "a@example.com", password: "secret" }, credentials: "include",
  });
});

test("every change sends the CSRF token, and reads do not", async () => {
  const client = await signedIn();
  const changes: [string, () => Promise<unknown>, number, unknown?][] = [
    ["POST /v1/expenses", () => client.createExpense(input, "key-12345"), 201, saved],
    ["PUT /v1/expenses/e%201", () => client.updateExpense("e 1", input, 3), 200, saved],
    ["DELETE /v1/expenses/e%201", () => client.deleteExpense("e 1"), 204],
    ["POST /v1/expenses/e%201/restore", () => client.restoreExpense("e 1"), 200, saved],
    ["POST /v1/expenses/e%201/reverse", () => client.reverseExpense("e 1", "2026-12-02", "key-67890"), 201, saved],
    ["PUT /v1/auth/organization", () => client.chooseOrganization("o"), 200, me("token-1")],
    ["POST /v1/auth/logout", () => client.signOut(), 204],
  ];
  for (const [call, run, status, body] of changes) {
    answer(status, body);
    await run();
    assert.equal(sent().call, call);
    assert.equal(sent().headers["X-CSRF-Token"], "token-1", call);
  }
  const reader = await signedIn();
  answer(200, { currency: "AED", expenses: [], totals: {
    actual_operating_total: "0.00", actual_excluded_inventory_total: "0.00",
    upcoming_operating_total: "0.00", upcoming_excluded_inventory_total: "0.00",
  } });
  await reader.listExpenses({ from: "2026-12-01", to: "2026-12-23" });
  assert.equal(sent().call, "GET /v1/expenses?from=2026-12-01&to=2026-12-23");
  assert.deepEqual(sent().headers, {});
});

test("creating and reversing send the key, and an edit sends the version", async () => {
  const client = await signedIn();
  answer(201, saved);
  await client.createExpense(input, "key-12345");
  assert.equal(sent().headers["Idempotency-Key"], "key-12345");
  assert.deepEqual(sent().body, input);
  answer(201, saved);
  await client.reverseExpense("e", "2026-12-02", "key-67890");
  assert.equal(sent().headers["Idempotency-Key"], "key-67890");
  assert.deepEqual(sent().body, { date: "2026-12-02" });
  answer(200, saved);
  await client.updateExpense("e", input, 3);
  assert.deepEqual(sent().body, { ...input, version: 3 });
  assert.equal(sent().headers["Idempotency-Key"], undefined);
});

test("a lost answer is told apart from a refusal", async () => {
  const client = await signedIn();
  fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  await assert.rejects(client.createExpense(input, "key-12345"), (e) => e instanceof ApiError && e.status === 0);
  answer(409, { detail: "Someone else changed this entry." });
  await assert.rejects(client.updateExpense("e", input, 1), (e) =>
    e instanceof ApiError && e.status === 409 && e.message === "Someone else changed this entry.");
});

test("401 ends the session once, and a wrong password or a late answer does not", async () => {
  const client = createHttpApi("https://api.test");
  const ended = vi.fn();
  client.onSessionEnded(ended);
  answer(401, { detail: "Please sign in." });
  assert.equal(await client.me(), null);
  answer(401, { detail: "The email or password is not correct." });
  await assert.rejects(client.signIn("a@example.com", "wrong"), /not correct/);
  assert.equal(ended.mock.calls.length, 0);

  answer(200, me("token-1"));
  await client.me();
  let arrive: (response: Response) => void = () => {};
  fetchMock.mockReturnValueOnce(new Promise((resolve) => { arrive = resolve; }));
  const late = client.listExpenses();
  answer(200, me("token-2"));
  await client.signIn("a@example.com", "secret");
  arrive(new Response("{}", { status: 401 }));
  await assert.rejects(late);
  assert.equal(ended.mock.calls.length, 0);

  answer(401, { detail: "Please sign in." });
  await assert.rejects(client.listExpenses(), /sign in/);
  assert.equal(ended.mock.calls.length, 1);
});

test("reports that do not exist yet are null, and other failures are errors", async () => {
  const client = await signedIn();
  const query = { from: "2026-12-01", to: "2026-12-23", marketplace: "all" as const };
  answer(404, { detail: "Not Found" });
  assert.equal(await client.getOverview(query), null);
  answer(404, { detail: "Not Found" });
  assert.equal(await client.listAdvisorFlags(query), null);
  answer(500, { detail: "Something went wrong." });
  await assert.rejects(client.getOverview(query), /went wrong/);
});

test("signing out reports a failure, because the session is still open", async () => {
  const client = await signedIn();
  fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  await assert.rejects(client.signOut(), /did not answer/);
  answer(401, { detail: "Please sign in." });
  await client.signOut();
});

test("a file is sent as it is, with the CSRF token", async () => {
  const client = await signedIn();
  const file = new Blob(["a,b"], { type: "text/csv" });
  answer(201, {
    id: "f", file_type: "csv", size_bytes: 3, sha256: "a".repeat(64), created_at: "", raw_expires_at: "",
    raw_deleted_at: null,
  });
  await client.addUploadFile("u 1", file, "csv");
  const [url, options] = fetchMock.mock.calls.at(-1)!;
  assert.equal(url, "https://api.test/v1/uploads/u%201/files?file_type=csv");
  assert.equal(options?.body, file);
  assert.deepEqual(options?.headers, { "Content-Type": "application/octet-stream", "X-CSRF-Token": "token-1" });
});

test("a file that the person stopped is not reported as a server problem", async () => {
  const client = await signedIn();
  const stop = new AbortController();
  fetchMock.mockImplementationOnce(async () => {
    stop.abort();
    throw stop.signal.reason;
  });
  await assert.rejects(client.addUploadFile("u", new Blob(["a"]), "csv", stop.signal), { name: "AbortError" });
});

test("an answer without a reason is explained, with its number", async () => {
  const client = await signedIn();
  // What a proxy sends while the server behind it restarts. HTTP/2 has no text next to the number.
  fetchMock.mockResolvedValueOnce(new Response("<html>Bad Gateway</html>", { status: 502 }));
  await assert.rejects(client.listExpenses(), new ApiError("The server could not answer just now (error 502). Wait a minute and try again.", 502));
  answer(500, { detail: ["not", "a", "text"] });
  await assert.rejects(client.listExpenses(), /could not answer just now \(error 500\)/);
  answer(404);
  await assert.rejects(client.listExpenses(), /did not accept this \(error 404\)/);
});
