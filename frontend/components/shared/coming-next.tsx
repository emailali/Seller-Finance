import type { LucideIcon } from "lucide-react";
import { Card } from "./card";

interface ComingNextProps {
  icon: LucideIcon;
  heading: string;
  summary: string;
  items: string[];
}

/** Says plainly that a page is not built yet, and what it will hold. */
export function ComingNext({ icon: Icon, heading, summary, items }: ComingNextProps) {
  return (
    <Card className="max-w-2xl">
      <span className="grid size-10 place-items-center rounded-lg border bg-subtle">
        <Icon className="size-5 text-muted-foreground" aria-hidden />
      </span>
      <h2 className="mt-4 font-semibold">{heading}</h2>
      <p className="mt-1 text-sm text-muted-foreground">{summary}</p>
      <h3 className="mt-5 text-xs font-medium text-muted-foreground">This page will hold</h3>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
        {items.map((item) => <li key={item}>{item}</li>)}
      </ul>
    </Card>
  );
}
