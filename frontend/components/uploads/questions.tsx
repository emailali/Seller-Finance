"use client";

import { Card } from "@/components/shared/card";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import type { Identification } from "@/lib/types";
import type { FileName } from "./reading-report";
import { ViewTitle } from "./view-title";

interface ReplaceQuestionProps {
  found: Identification;
  fileName: FileName;
  onReplace: () => void;
  onCancel: () => void;
}

/** All of the files were saved before. Reading them again is the person's decision, and never a dead end. */
export function ReplaceQuestion({ found, fileName, onReplace, onCancel }: ReplaceQuestionProps) {
  return (
    <Card className="max-w-2xl">
      <ViewTitle>This was saved before</ViewTitle>
      <ul className="mt-2 space-y-1.5 text-sm">
        {found.files.flatMap(({ file_id: id, problem }) => problem ? [
          <li key={id} className="wrap-anywhere"><span className="font-medium">{fileName(id)}:</span> {problem.detail}</li>,
        ] : [])}
      </ul>
      <p className="mt-2 max-w-prose text-sm text-muted-foreground">
        You can have it read again. You see the old and the new reading side by side first, nothing counts twice, and the
        earlier version stays in the history.
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <TactileButton className="hover:bg-primary-hover" onClick={onReplace}>Replace / rebuild anyway</TactileButton>
        <Button variant="outline" onClick={onCancel}>Cancel this upload</Button>
      </div>
    </Card>
  );
}
