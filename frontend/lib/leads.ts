import type { LEAD_MARKETPLACES, LEAD_REGIONS } from "./codes";
import { BRAND } from "./navigation";

export interface Lead {
  name: string;
  email: string;
  region: (typeof LEAD_REGIONS)[number];
  marketplace: (typeof LEAD_MARKETPLACES)[number] | null;
  notes: string;
  /** The part of the site, such as "welcome" or "analytics". */
  source: string;
  /** A field that people do not see. */
  website: string;
}

const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "");

/** Resolves only when the email service took the message. On any failure the form keeps it and offers to copy it. */
export async function sendLead(lead: Lead): Promise<void> {
  if (!baseUrl) throw new Error("This version has no server, so the message was not sent.");
  const response = await fetch(`${baseUrl}/v1/leads`, {
    method: "POST", credentials: "omit", headers: { "Content-Type": "application/json" }, body: JSON.stringify(lead),
  }).catch(() => {
    throw new Error("The server did not answer, so the message was not sent.");
  });
  if (response.ok) return;
  const problem = await response.json().catch(() => null);
  throw new Error(typeof problem?.detail === "string" ? problem.detail : "The message was not sent.");
}

export const SUBJECT = `${BRAND}: message from the website`;

/** The message as text, to paste into any mail program. */
export function leadText(lead: Lead): string {
  return [
    `Name: ${lead.name || "-"}`, `Email: ${lead.email || "-"}`, `Region: ${lead.region}`,
    `Marketplace: ${lead.marketplace ?? "-"}`, "", lead.notes.trim() || "-",
  ].join("\n");
}

export const mailto = (address: string, text: string) =>
  `mailto:${address}?subject=${encodeURIComponent(SUBJECT)}&body=${encodeURIComponent(text)}`;
