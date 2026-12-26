import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";
import { redact } from "./redaction";

// The same cases as the server's own test, so both take out the same.
const CASES: [string, string, string][] = JSON.parse(readFileSync("../tests/fixtures/redaction.json", "utf8"));

test.each(CASES)("%s", (_, text, expected) => {
  assert.equal(redact(text), expected);
  assert.equal(redact(expected), expected);
});
