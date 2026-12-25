"use client";

import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { CONTACT_EMAIL } from "@/lib/site";
import { CopyButton } from "./copy-button";
import { LeadForm } from "./lead-form";

interface ContactDrawerProps {
  source: string;
  notes?: string;
  /** The button that opens it. */
  children: React.ReactNode;
}

/** The same form as on the public page, from anywhere. */
export function ContactDrawer({ source, notes, children }: ContactDrawerProps) {
  return (
    <Sheet>
      <SheetTrigger asChild>{children}</SheetTrigger>
      <SheetContent className="w-full overflow-y-auto bg-card p-5 sm:max-w-md">
        <div className="pr-8">
          <SheetTitle>Contact us</SheetTitle>
          <SheetDescription className="mt-1">
            Write to us here and we answer by email.
          </SheetDescription>
        </div>
        {CONTACT_EMAIL && (
          <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-subtle/60 px-3 py-2 text-sm">
            <a href={`mailto:${CONTACT_EMAIL}`} className="mr-auto min-w-0 break-all underline underline-offset-4">
              {CONTACT_EMAIL}
            </a>
            <CopyButton label="Copy address" text={() => CONTACT_EMAIL!} />
          </div>
        )}
        <LeadForm source={source} notes={notes} submitLabel="Send message" />
      </SheetContent>
    </Sheet>
  );
}
