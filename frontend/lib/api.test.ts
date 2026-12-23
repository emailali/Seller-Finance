import assert from "node:assert/strict";
import { afterEach, beforeEach, test, vi } from "vitest";

beforeEach(() => vi.resetModules());
afterEach(() => vi.unstubAllEnvs());

function env(node: string, url: string, sample: string) {
  vi.stubEnv("NODE_ENV", node);
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", url);
  vi.stubEnv("NEXT_PUBLIC_USE_SAMPLE_DATA", sample);
}

test("production without a backend URL refuses to start on sample data", async () => {
  for (const sample of ["", "false", "1"]) {
    vi.resetModules();
    env("production", "", sample);
    await assert.rejects(import("./api"), /NEXT_PUBLIC_API_BASE_URL/, sample);
  }
});

test("sample data runs only in development or when a demo build asks for it", async () => {
  env("development", "", "");
  assert.equal((await import("./api")).isMockApi, true);
  vi.resetModules();
  env("production", "", "true");
  assert.equal((await import("./api")).isMockApi, true);
});

test("a backend URL always wins over the sample data switch", async () => {
  env("production", "https://api.example.com", "true");
  assert.equal((await import("./api")).isMockApi, false);
});
