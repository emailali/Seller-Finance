"use client";

import { useId, useState } from "react";
import { useSession } from "@/components/session/session-provider";
import { Problem, useAction } from "@/components/session/session-screens";
import { TactileButton } from "@/components/shared/tactile-button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export function RenameDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="bg-card">
        <DialogHeader>
          <DialogTitle>Rename workspace</DialogTitle>
          <DialogDescription>Your team sees this name in the app and in invitations.</DialogDescription>
        </DialogHeader>
        <RenameForm onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function RenameForm({ onDone }: { onDone: () => void }) {
  const id = useId();
  const session = useSession();
  const [name, setName] = useState(session?.organization.name ?? "");
  const { busy, error, run } = useAction();
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          await session!.renameOrganization(name);
          onDone();
        });
      }}
    >
      <Label htmlFor={id} className="mb-1.5">Name of the workspace</Label>
      <Input
        id={id} name="organization" autoComplete="organization" required maxLength={120}
        value={name} onChange={(event) => setName(event.target.value)} onFocus={(event) => event.target.select()}
      />
      <TactileButton type="submit" aria-disabled={busy} className="mt-4 w-fit hover:bg-primary-hover">
        {busy ? "Saving…" : "Save name"}
      </TactileButton>
      <Problem text={error} />
    </form>
  );
}
