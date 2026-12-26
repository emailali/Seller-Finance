import type { ISSUE_KINDS } from "./codes";
import { redact } from "./redaction";

export type IssueKind = (typeof ISSUE_KINDS)[number];

export const ISSUE_LABEL: Record<IssueKind, string> = {
  wrong_figure: "A figure looks wrong",
  upload: "A problem with an upload",
  not_working: "Something does not work",
  unclear: "Something is unclear",
  other: "Something else",
};

/** All that a report says about the browser. Nothing here can name a person, an order or an amount. */
export interface Diagnostics {
  page: string;
  build: string;
  viewport: string;
  occurred_at: string;
}

export interface Issue extends Diagnostics {
  /** Made once for each report, so that trying again after a failure is not a second report. */
  reference: string;
  kind: IssueKind;
  message: string;
  wants_answer: boolean;
}

/** The version of the web app, or "unknown" outside Render. */
export const BUILD = /^[0-9a-f]{7,40}$/.test(process.env.NEXT_PUBLIC_BUILD ?? "") ? process.env.NEXT_PUBLIC_BUILD! : "unknown";

/** The path alone. A query can hold an order number, and a path with anything but words is left out. */
export const safePage = (pathname: string) => (/^\/[a-z-]{0,40}$/.test(pathname) ? pathname : "/");

export function diagnostics(pathname: string): Diagnostics {
  return {
    page: safePage(pathname),
    build: BUILD,
    viewport: `${window.innerWidth}x${window.innerHeight}`,
    occurred_at: `${new Date().toISOString().slice(0, 19)}Z`,
  };
}

/** What is sent, and also what "Copy report" copies. */
export const prepared = (issue: Issue): Issue => ({ ...issue, message: redact(issue.message).trim() });

export function issueText(issue: Issue): string {
  const { kind, message, page, build, viewport, occurred_at, reference } = prepared(issue);
  return [
    message || "-", "", `Kind: ${ISSUE_LABEL[kind]}`, `Page: ${page}`, `Version: ${build}`, `Window: ${viewport}`,
    `Time: ${occurred_at}`, `Reference: ${reference}`,
  ].join("\n");
}
