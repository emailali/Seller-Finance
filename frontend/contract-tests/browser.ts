import assert from "node:assert/strict";
import { inject } from "vitest";
import { ApiError, createHttpApi } from "@/lib/api";
import type { ExpenseInput } from "@/lib/types";

export const API_URL = inject("apiUrl");
export const ORIGIN = "http://localhost:3000";
export const PASSWORD = "contract-tests-only";

export interface Exchange {
  status: number;
  headers: Headers;
  /** The body exactly as it was sent. */
  text: string;
  json: unknown;
}

const realFetch = globalThis.fetch;

/**
 * One person's browser: the frontend's own API client, over real HTTP.
 *
 * Node's fetch keeps no cookies and sends no Origin. Those two are added here, and everything else is as `lib/api.ts`
 * sends it. The client already runs every answer through `lib/contract.ts`.
 */
export class Browser {
  readonly api = createHttpApi(API_URL);
  last!: Exchange;
  private cookie = "";
  private csrf = "";

  /** Runs one call of the client with this browser's cookie. */
  async run<T>(call: (api: Browser["api"]) => Promise<T>): Promise<T> {
    globalThis.fetch = (url, options) => this.send(String(url), options);
    try {
      return await call(this.api);
    } finally {
      globalThis.fetch = realFetch;
    }
  }

  async send(url: string, options: RequestInit = {}): Promise<Response> {
    const headers = new Headers(options.headers);
    headers.set("Origin", ORIGIN);
    if (this.cookie) headers.set("Cookie", this.cookie);
    const response = await realFetch(url, { ...options, headers });
    for (const cookie of response.headers.getSetCookie()) this.cookie = cookie.split(";")[0];
    const text = await response.clone().text();
    this.last = {
      status: response.status,
      headers: response.headers,
      text,
      json: /json/.test(response.headers.get("content-type") ?? "") && text ? JSON.parse(text) : text,
    };
    return response;
  }

  /** A request that the client would never make. Sends the current CSRF token unless told otherwise. */
  async raw(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<Exchange> {
    await this.send(`${API_URL}${path}`, {
      method,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": this.csrf, ...headers },
      body: typeof body === "string" ? body : JSON.stringify(body),
    });
    return this.last;
  }

  async signIn(email: string) {
    const me = await this.run((api) => api.signIn(email, PASSWORD));
    this.csrf = me.csrf_token;
    return me;
  }

  /** The client must reject with the server's own sentence. Returns the exchange. */
  async refused(status: number, text: RegExp, call: (api: Browser["api"]) => Promise<unknown>): Promise<Exchange> {
    await assert.rejects(this.run(call), (error) => {
      assert.ok(error instanceof ApiError, String(error));
      assert.equal(error.status, status, error.message);
      assert.equal(error.message, (this.last.json as { detail: string }).detail);
      assert.match(error.message, text);
      return true;
    });
    return checkError(this.last, status, text);
  }
}

/** Every error is one readable sentence, and nothing else (C5). */
export function checkError(exchange: Exchange, status: number, text: RegExp): Exchange {
  assert.equal(exchange.status, status, exchange.text);
  assert.match(exchange.headers.get("content-type") ?? "", /^application\/json/);
  const body = exchange.json as Record<string, unknown>;
  assert.deepEqual(Object.keys(body), ["detail"]);
  assert.equal(typeof body.detail, "string");
  assert.match(body.detail as string, text);
  return exchange;
}

let people = 0;
/** A new address each time, so runs on the same database never meet. */
export const newEmail = () => `person-${Date.now()}-${++people}@example.com`;

/** Done by an administrator, not through the API. Returns the id. */
export async function newOrganization(name: string, email: string): Promise<string> {
  const created = await realFetch(`${API_URL}/test/organization?${new URLSearchParams({ name, email })}`);
  assert.equal(created.status, 200);
  return created.text();
}

/** Someone who is signed in and owns a new organization. */
export async function newOwner(name = "Contract Trading"): Promise<Browser> {
  const email = newEmail();
  await newOrganization(name, email);
  const owner = new Browser();
  await owner.signIn(email);
  return owner;
}

export async function join(owner: Browser, role: string): Promise<Browser> {
  const email = newEmail();
  const added = await owner.raw("POST", "/v1/members", { email, role });
  assert.equal(added.status, 201, added.text);
  const person = new Browser();
  await person.signIn(email);
  return person;
}

export const newKey = () => crypto.randomUUID();
export const input = (fields: Partial<ExpenseInput>): ExpenseInput => ({
  amount: "105.00", vat_amount: null, description: "Office rent", date: "2026-01-15", category: "Rent", note: "",
  treatment: "operating", currency: "AED", ...fields,
});
