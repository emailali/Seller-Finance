"use client";

import { FileSpreadsheet, UploadCloud, X } from "lucide-react";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import type { UploadFileType, UploadList } from "@/lib/types";
import { checkFile, formatBytes } from "@/lib/uploads";
import { cn } from "@/lib/utils";

export interface ChosenFile {
  key: string;
  file: File;
  type: UploadFileType;
  /** The server has it. */
  isSent: boolean;
  /** Of its content, once the server had it. */
  sha256: string | null;
  /** Why the server refused it. */
  error: string | null;
}

interface FilePickerProps {
  files: ChosenFile[];
  limits: UploadList["limits"];
  onAdd: (files: ChosenFile[]) => void;
  onRemove: (key: string) => void;
}

const isSame = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;

export function FilePicker({ files, limits, onAdd, onRemove }: FilePickerProps) {
  const id = useId();
  const [over, setOver] = useState(false);
  const [refused, setRefused] = useState<string[]>([]);

  function take(list: FileList) {
    const problems: string[] = [];
    const added: ChosenFile[] = [];
    for (const file of list) {
      if ([...files, ...added].some((known) => isSame(known.file, file))) continue;
      const found = checkFile(file, limits);
      if ("problem" in found) problems.push(`${file.name}: ${found.problem}`);
      else if (files.length + added.length >= limits.max_files)
        problems.push(`${file.name}: An upload can hold at most ${limits.max_files} files.`);
      else added.push({ key: crypto.randomUUID(), file, type: found.type, isSent: false, sha256: null, error: null });
    }
    setRefused(problems);
    if (added.length > 0) onAdd(added);
  }

  return (
    <div>
      <label
        htmlFor={`${id}-files`}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          take(event.dataTransfer.files);
        }}
        className={cn(
          "flex cursor-pointer flex-col items-center gap-1 rounded-xl border border-dashed border-input px-4 py-8 text-center transition-colors hover:bg-subtle has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring",
          over && "border-primary bg-primary-tint",
        )}
      >
        <UploadCloud className="mb-1 size-6 text-muted-foreground" aria-hidden />
        <span className="text-sm font-medium">Choose files, or drop them here</span>
        <span id={`${id}-limits`} className="text-xs text-muted-foreground">
          CSV, TSV, TXT or Excel (.xlsx), up to {formatBytes(limits.max_file_bytes)} each and {limits.max_files} files
        </span>
        <input
          id={`${id}-files`} type="file" multiple accept=".csv,.txt,.tsv,.tab,.xlsx" className="sr-only"
          aria-describedby={`${id}-limits`}
          onChange={(event) => {
            if (event.target.files) take(event.target.files);
            // So that choosing the same file again is noticed.
            event.target.value = "";
          }}
        />
      </label>
      {refused.length > 0 && (
        <div role="alert" className="mt-2 text-sm text-status-discrepancy-ink">
          <ul className="space-y-1">
            {refused.map((text) => <li key={text} className="wrap-anywhere">{text}</li>)}
          </ul>
        </div>
      )}
      {files.length > 0 && (
        <ul aria-label="Chosen files" className="mt-3 divide-y rounded-lg border">
          {files.map(({ key, file, error }) => (
            <li key={key} className="flex items-center gap-3 px-3 py-2">
              <FileSpreadsheet className="size-4 shrink-0 text-muted-foreground" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm" title={file.name}>{file.name}</p>
                {error
                  ? <p className="text-xs text-status-discrepancy-ink">Not accepted: {error}</p>
                  : <p className="num text-xs text-muted-foreground">{formatBytes(file.size)}</p>}
              </div>
              <Button variant="ghost" size="icon-sm" aria-label={`Remove ${file.name}`} onClick={() => onRemove(key)}>
                <X />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
