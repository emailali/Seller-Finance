"use client";

import { ArrowLeftRight, ChevronsUpDown, LogOut, Pencil, Users } from "lucide-react";
import { useState } from "react";
import { useSession } from "@/components/session/session-provider";
import { ROLE_LABEL } from "@/components/session/session-screens";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel,
  DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";
import { RenameDialog } from "./rename-dialog";
import { navItemClass } from "./sidebar-nav";
import { TeamDialog } from "./team-dialog";

export function AccountMenu() {
  const session = useSession();
  const [error, setError] = useState<string | null>(null);
  const [teamOpen, setTeamOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const name = session?.organization.name ?? "My workspace";
  const others = session?.organizations.filter(({ id }) => id !== session.organization.id) ?? [];

  function run(action: () => Promise<void>) {
    setError(null);
    action().catch((cause: unknown) => setError(cause instanceof Error ? cause.message : "That did not work."));
  }

  return (
    <>
      <p role="alert" className="px-2.5 text-xs text-status-discrepancy-ink empty:hidden">{error}</p>
      <DropdownMenu>
        <DropdownMenuTrigger className={cn(navItemClass, "h-11")}>
          <span className="grid size-7 shrink-0 place-items-center rounded-full border bg-subtle text-xs font-semibold text-foreground" aria-hidden>
            {session ? Array.from(name)[0].toUpperCase() : "W"}
          </span>
          <span className="flex-1 truncate">{name}</span>
          <ChevronsUpDown className="size-4" aria-hidden />
        </DropdownMenuTrigger>
        <DropdownMenuContent side="top" align="start" className="w-54">
          <DropdownMenuLabel>
            <span className="block truncate">{name}</span>
            <span className="block text-xs font-normal text-muted-foreground">
              {session ? ROLE_LABEL[session.organization.role] : "Sample data has no sign-in"}
            </span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          {session && others.length > 0 && (
            <>
              {others.map((other) => (
                <DropdownMenuItem key={other.id} onSelect={() => run(() => session.chooseOrganization(other.id))}>
                  <ArrowLeftRight /> <span className="truncate">Switch to {other.name}</span>
                </DropdownMenuItem>
              ))}
              <DropdownMenuSeparator />
            </>
          )}
          <DropdownMenuItem disabled={!session} onSelect={() => setTeamOpen(true)}><Users /> Team members</DropdownMenuItem>
          {session?.organization.role === "owner" && (
            <DropdownMenuItem onSelect={() => setRenameOpen(true)}><Pencil /> Rename workspace</DropdownMenuItem>
          )}
          <DropdownMenuItem disabled={!session} onSelect={() => session && run(session.signOut)}>
            <LogOut /> Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {session && <TeamDialog open={teamOpen} onOpenChange={setTeamOpen} />}
      {session && <RenameDialog open={renameOpen} onOpenChange={setRenameOpen} />}
    </>
  );
}
