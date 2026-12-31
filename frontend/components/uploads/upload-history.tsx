"use client";

import { Card } from "@/components/shared/card";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import type { DataStatus, Upload, UploadState } from "@/lib/types";
import { failureLabel, formatBytes, formatMoment, hasEnded, rawFilesDeleted, REPORT } from "@/lib/uploads";

const OPEN = { status: "incomplete", label: "Not saved yet" } as const;
const STATE: Record<UploadState, { status: DataStatus; label: string }> = {
  uploaded: OPEN, inspected: OPEN, identified: OPEN, mapped: OPEN, validated: OPEN, previewed: OPEN,
  confirmed: { status: "incomplete", label: "Being saved" },
  processing: { status: "incomplete", label: "Being saved" },
  processed: { status: "complete", label: "Saved" },
  failed: { status: "discrepancy", label: "Refused" },
  cancelled: { status: "incomplete", label: "Cancelled" },
  expired: { status: "incomplete", label: "Expired" },
  reset: { status: "incomplete", label: "Reset, counts nowhere" },
  unknown: { status: "incomplete", label: "Reload the page to see" },
};
const isWaiting = ({ state }: Upload) => STATE[state] === OPEN;

function rawFileText(upload: Upload): string | null {
  if (upload.files.length === 0) return null;
  if (rawFilesDeleted(upload)) return "Raw files deleted";
  if (hasEnded(upload)) return "Raw files not deleted yet";
  const until = upload.files.map((file) => file.raw_expires_at).sort()[0];
  return `Waits until ${formatMoment(until)}`;
}

interface UploadHistoryProps {
  uploads: Upload[];
  /** A viewer sees the list and the results only. */
  canEdit: boolean;
  onContinue: (upload: Upload) => void;
  onCancel: (upload: Upload) => void;
  onShow: (upload: Upload) => void;
}

export function UploadHistory({ uploads, canEdit, onContinue, onCancel, onShow }: UploadHistoryProps) {
  return (
    <Card aria-labelledby="history-title">
      <h2 id="history-title" className="font-semibold">Earlier uploads</h2>
      {uploads.length === 0 && <p className="mt-1 text-sm text-muted-foreground">Nothing was uploaded yet.</p>}
      <ul className="mt-2 divide-y">
        {uploads.map((upload) => {
          const title = upload.report_type ? REPORT[upload.report_type].title : "Report not known";
          const moment = formatMoment(upload.created_at);
          const count = upload.files.length;
          return (
            <li key={upload.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3 last:pb-0">
              <div className="min-w-0 flex-1 basis-64">
                <p className="text-sm font-medium">{title}</p>
                <p className="text-xs text-muted-foreground">
                  {[
                    moment,
                    `${count} ${count === 1 ? "file" : "files"}`,
                    upload.currency,
                    count > 0 && upload.files.map((file) => formatBytes(file.size_bytes)).join(" + "),
                    rawFileText(upload),
                  ].filter(Boolean).join(" · ")}
                </p>
                {upload.state === "failed" && (
                  <p className="mt-0.5 text-xs text-status-discrepancy-ink">
                    Nothing was saved, because {failureLabel(upload.failure_code)}.
                  </p>
                )}
                {upload.state === "expired" && (
                  <p className="mt-0.5 text-xs text-muted-foreground">It was not confirmed in time, so nothing was saved.</p>
                )}
              </div>
              {upload.currency_note_is_unread && <StatusBadge status="estimated" label="Currency note not understood" />}
              <StatusBadge {...STATE[upload.state]} />
              {canEdit && isWaiting(upload) && (
                <div className="flex gap-2">
                  {count > 0 && (
                    <Button
                      variant="outline" size="sm" aria-label={`Continue the upload of ${moment}`}
                      onClick={() => onContinue(upload)}
                    >
                      Continue
                    </Button>
                  )}
                  <Button
                    variant="ghost" size="sm" aria-label={`Cancel the upload of ${moment}`}
                    onClick={() => onCancel(upload)}
                  >
                    Cancel
                  </Button>
                </div>
              )}
              {upload.state === "processed" && (
                <Button
                  variant="outline" size="sm" aria-label={`Show result of ${moment}`}
                  onClick={() => onShow(upload)}
                >
                  Show result
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
