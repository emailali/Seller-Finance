import type { LucideIcon } from "lucide-react";

/** A neutral note about where a figure comes from. It is no status, so it has no status colour. */
export function Tag({ icon: Icon, children }: { icon: LucideIcon; children: React.ReactNode }) {
  return (
    <span className="inline-flex w-fit shrink-0 items-center gap-1 rounded-md border border-primary/40 bg-primary-tint px-1.5 py-0.5 text-xs font-medium whitespace-nowrap text-primary-ink">
      <Icon className="size-3.5" aria-hidden />
      {children}
    </span>
  );
}
