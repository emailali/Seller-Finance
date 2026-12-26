import { test } from "vitest";
import { ISSUE_KINDS } from "@/lib/codes";
import { prepared, type Issue } from "@/lib/issues";
import { join, newKey, newOwner } from "./browser";

const issue = (more: Partial<Issue> = {}): Issue => prepared({
  reference: newKey(), kind: "other", message: "Mona 0501234567", wants_answer: false, page: "/analytics",
  build: "unknown", viewport: "1280x800", occurred_at: "2026-12-26T01:04:03Z", ...more,
});

/** This server has no mail service, so a report that is right in every way ends in this error. */
const NOT_SENT = /Your report was not sent: email is not set up on the server/;

test("the server understands every kind of report, and does not claim to have sent it", async () => {
  const owner = await newOwner();
  for (const kind of ISSUE_KINDS.slice(0, 4)) await owner.refused(503, NOT_SENT, (api) => api.reportIssue(issue({ kind })));
  const viewer = await join(owner, "viewer");
  await viewer.refused(503, NOT_SENT, (api) => api.reportIssue(issue({ kind: ISSUE_KINDS[4] })));
  await viewer.refused(422, /message/i, (api) => api.reportIssue(issue({ message: " " })));
});
