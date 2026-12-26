"use client";

import { TriangleAlert } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { useSession } from "@/components/session/session-provider";
import { ROLE_LABEL } from "@/components/session/session-screens";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { teamApi } from "@/lib/api";
import type { AddedMember, TeamMember } from "@/lib/types";

const ROLES = ["accountant", "viewer", "owner"] as const satisfies readonly TeamMember["role"][];
const field =
  "h-9 w-full rounded-md border border-input bg-card px-2.5 text-base shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 md:text-sm";

function added({ email, invitation }: AddedMember): string {
  if (invitation === "link") return `${email} was added. We emailed them a link to choose a password.`;
  if (invitation === "notice") return `${email} was added. They have an account, so we emailed them where to sign in.`;
  if (invitation === "not_sent")
    return `${email} was added, but the email did not go out. Ask them to choose “Forgot your password?” on the sign-in page.`;
  return `${email} was added. This server sends no emails, so please tell them.`;
}

export function TeamDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85dvh] overflow-y-auto bg-card">
        <DialogHeader>
          <DialogTitle>Team members</DialogTitle>
          <DialogDescription>Accountants can change records. Viewers can only read. Owners also manage this list.</DialogDescription>
        </DialogHeader>
        <Team />
      </DialogContent>
    </Dialog>
  );
}

function Team() {
  const id = useId();
  const session = useSession();
  const [members, setMembers] = useState<TeamMember[] | null>(null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<TeamMember["role"]>("accountant");
  const [removing, setRemoving] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ text: string; isProblem: boolean } | null>(null);
  const isOwner = session?.organization.role === "owner";
  const fail = (cause: unknown) =>
    setSaid({ text: cause instanceof Error ? cause.message : "That did not work.", isProblem: true });
  useEffect(() => { teamApi!.members().then(setMembers).catch(fail); }, []);

  async function run(action: () => Promise<string>) {
    if (busy) return;
    setBusy(true);
    setSaid(null);
    try {
      const text = await action();
      setMembers(await teamApi!.members());
      setSaid({ text, isProblem: false });
    } catch (cause) {
      fail(cause);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-w-0 gap-4">
      {members ? (
        <ul className="divide-y rounded-lg border">
          {members.map((member) => {
            const name = member.email ?? "Email not available right now";
            const isMe = member.user_id === session?.userId;
            return (
              <li key={member.user_id} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5 text-sm">
                <span className="min-w-0 flex-1 basis-40">
                  <span className="block break-all">{name}{isMe && " (you)"}</span>
                  <span className="block text-xs text-muted-foreground">
                    {ROLE_LABEL[member.role]}{member.pending && ", has not chosen a password yet"}
                  </span>
                </span>
                {isOwner && member.pending && removing !== member.user_id && (
                  <Button
                    variant="outline" size="sm" aria-disabled={busy} aria-label={`Send ${name} a new link`}
                    onClick={() => void run(async () => {
                      await teamApi!.inviteAgain(member.user_id);
                      return `We emailed ${name} a new link. It works once, usually for one hour.`;
                    })}
                  >
                    Send a new link
                  </Button>
                )}
                {isOwner && !isMe && (removing === member.user_id ? (
                  <span className="flex gap-2">
                    <Button
                      variant="destructive" size="sm" aria-disabled={busy} autoFocus aria-label={`Remove ${name} now`}
                      onClick={() => void run(async () => {
                        await teamApi!.removeMember(member.user_id);
                        setRemoving(null);
                        return `${name} was removed and signed out.`;
                      })}
                    >
                      Remove now
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => setRemoving(null)}>Keep</Button>
                  </span>
                ) : (
                  <Button variant="ghost" size="sm" aria-label={`Remove ${name}`} onClick={() => setRemoving(member.user_id)}>
                    Remove
                  </Button>
                ))}
              </li>
            );
          })}
        </ul>
      ) : !said && <p role="status" className="text-sm text-muted-foreground">Loading…</p>}

      {isOwner && (
        <form
          className="grid gap-3 sm:grid-cols-[1fr_auto]"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              const member = await teamApi!.addMember(email, role);
              setEmail("");
              return added(member);
            });
          }}
        >
          <div className="min-w-0">
            <Label htmlFor={`${id}-email`} className="mb-1.5">Email of the person to add</Label>
            <Input
              id={`${id}-email`} type="email" autoComplete="off" required maxLength={254}
              value={email} onChange={(event) => setEmail(event.target.value)}
            />
          </div>
          <div>
            <Label htmlFor={`${id}-role`} className="mb-1.5">Role</Label>
            <select
              id={`${id}-role`} value={role} className={field}
              onChange={(event) => setRole(event.target.value as TeamMember["role"])}
            >
              {ROLES.map((one) => <option key={one} value={one}>{ROLE_LABEL[one]}</option>)}
            </select>
          </div>
          <TactileButton type="submit" aria-disabled={busy} className="w-fit hover:bg-primary-hover">
            {busy ? "Saving…" : "Add person"}
          </TactileButton>
        </form>
      )}
      <p role="status" className="text-sm empty:hidden">{said && !said.isProblem && said.text}</p>
      <div role="alert" className="empty:hidden">
        {said?.isProblem && (
          <p className="flex gap-2 text-sm text-status-discrepancy-ink">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> <span>{said.text}</span>
          </p>
        )}
      </div>
    </div>
  );
}
