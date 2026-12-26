import { cn } from "@/lib/utils";

/**
 * Tables without sideways scrolling. As the card narrows, a column hides (`from`), and what it held shows under a
 * column that stays (`under`). The card needs `@container`.
 */
export const FROM = { small: "@max-xl:hidden", medium: "@max-3xl:hidden", wide: "@max-5xl:hidden" } as const;
export const UNDER = { small: "@xl:hidden", medium: "@3xl:hidden", wide: "@5xl:hidden" } as const;
type Width = keyof typeof FROM;

interface HeadProps {
  children: React.ReactNode;
  from?: Width;
  isNumber?: boolean;
  first?: boolean;
  /** In line with cells that end at the edge of the card. */
  last?: boolean;
}
export const Head = ({ children, from, isNumber, first, last }: HeadProps) => (
  <th
    scope="col"
    className={cn(
      "px-3 py-2 font-medium whitespace-nowrap @max-xl:px-2", isNumber ? "text-right" : "text-left",
      first && "pl-5 @max-xl:pl-4", last && "pr-5 @max-xl:pr-4", from && FROM[from],
    )}
  >
    {children}
  </th>
);

export const RowHead = ({ children }: { children: React.ReactNode }) => (
  <th scope="row" className="px-3 py-2.5 pl-5 text-left font-normal @max-xl:px-2 @max-xl:pl-4">{children}</th>
);

export const Cell = ({ children, from, isNumber, className }: Omit<HeadProps, "first" | "last"> & { className?: string }) => (
  <td className={cn("px-3 py-2.5 @max-xl:px-2", isNumber && "text-right", from && FROM[from], className)}>{children}</td>
);

/** What a hidden column held. */
export const Under = ({ children, from }: { children: React.ReactNode; from?: Width }) => (
  <span className={cn("mt-0.5 block text-xs font-normal text-muted-foreground", from && UNDER[from])}>{children}</span>
);

export function DataTable({ label, head, children }: { label: string; head: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="max-h-[34rem] overflow-auto border-t" tabIndex={0} role="region" aria-label={label}>
      <table className="w-full text-sm @max-[19rem]:[&_:is(td,thead_th)]:px-1 @max-[19rem]:[&_th_span]:whitespace-normal">
        <thead className="sticky top-0 z-10 bg-subtle text-xs"><tr>{head}</tr></thead>
        <tbody className="divide-y [&>tr]:align-top [&>tr:hover]:bg-subtle">{children}</tbody>
      </table>
    </div>
  );
}
