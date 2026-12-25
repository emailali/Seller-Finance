import { Card } from "./card";
import { InfoTip } from "./info-tip";

interface StatProps {
  title: string;
  /** What the figure is, and what it is not. */
  info?: React.ReactNode;
  /** The figure. Use HeroMoney or HeroFigure, which shrink to fit. */
  children: React.ReactNode;
  /** One short line or a chip. */
  foot?: React.ReactNode;
}

/** A compact card with one figure. */
export function Stat({ title, info, children, foot }: StatProps) {
  return (
    <Card aria-label={title} className="flex min-w-0 flex-col p-4 max-sm:p-3">
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-xs font-medium text-muted-foreground">{title}</h2>
        {info && <InfoTip about={title}>{info}</InfoTip>}
      </div>
      <div className="@container mt-2 flex min-h-9 items-center leading-none font-semibold tracking-tight">{children}</div>
      {foot && <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">{foot}</div>}
    </Card>
  );
}

/** In place of a figure that is not known. */
export const NoFigure = ({ children }: { children: React.ReactNode }) => (
  <span className="text-sm leading-tight font-normal tracking-normal text-muted-foreground">{children}</span>
);
