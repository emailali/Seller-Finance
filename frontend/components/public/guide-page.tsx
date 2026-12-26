import Link from "next/link";
import { TactileButton } from "@/components/shared/tactile-button";
import { guide, GUIDES, guidePath, type GuideSlug } from "@/lib/guides";
import { BRAND } from "@/lib/navigation";
import { article, breadcrumbs, organization } from "@/lib/seo";
import { HOME } from "@/lib/site";
import { cn } from "@/lib/utils";
import { JsonLd } from "./json-ld";

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

/** The frame of every guide. Its text is plain HTML, styled by `.guide` in globals.css. */
export function GuidePage({ slug, intro, children }: { slug: GuideSlug; intro: React.ReactNode; children: React.ReactNode }) {
  const it = guide(slug);
  const trail = [{ name: "Home", path: HOME }, { name: "Guides", path: "/guides" }, { name: it.title, path: guidePath(slug) }];
  return (
    <div className="mx-auto max-w-3xl px-4 py-10 md:px-6 md:py-14">
      <JsonLd graph={[organization, breadcrumbs(trail), article(it)]} />
      <nav aria-label="Breadcrumb" className="text-sm text-muted-foreground">
        <ol className="flex flex-wrap items-center gap-x-2 leading-6">
          {trail.map(({ name, path }, index) => (
            <li key={path} className="flex gap-2">
              {index < trail.length - 1
                ? <Link href={path} className="inline-flex min-h-6 items-center underline-offset-4 hover:text-foreground hover:underline">{name}</Link>
                : <span aria-current="page">{name}</span>}
              {/* After the name, so that no line starts with it on a phone. */}
              {index < trail.length - 1 && <span aria-hidden>/</span>}
            </li>
          ))}
        </ol>
      </nav>
      <article className="guide mt-6">
        <h1>{it.heading}</h1>
        <p className="lead">{intro}</p>
        <p className="text-sm text-muted-foreground">Checked on <time dateTime={it.updated}>{day.format(new Date(it.updated))}</time></p>
        {children}
      </article>
      <aside className="mt-12 rounded-xl border bg-card p-5 md:p-6">
        <h2 className="text-lg font-semibold tracking-tight">Let {BRAND} do the adding up</h2>
        <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
          It reads the reports, matches them to your bank and shows every row it cannot explain. Accounts are by invitation.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3">
          <TactileButton href={`${HOME}#invitation`} className="hover:bg-primary-hover">Ask for an invitation</TactileButton>
          <Link href={`${HOME}#sample`} className="py-1.5 text-sm font-medium underline underline-offset-4">Try it on a sample file</Link>
        </div>
      </aside>
      <section className="mt-12">
        <h2 className="text-lg font-semibold tracking-tight">Read next</h2>
        <GuideList without={slug} className="mt-3" />
      </section>
    </div>
  );
}

export function GuideList({ without, className }: { without?: GuideSlug; className?: string }) {
  return (
    <ul className={cn("divide-y border-y", className)}>
      {GUIDES.filter(({ slug }) => slug !== without).map(({ slug, title, summary }) => (
        <li key={slug}>
          <Link href={guidePath(slug)} className="group block py-4">
            <span className="font-medium underline-offset-4 group-hover:underline">{title}</span>
            <span className="mt-0.5 block text-sm text-muted-foreground">{summary}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** A table that turns into short lists on a phone. The first cell of a row names it. */
export function GuideTable({ caption, head, rows }: { caption: string; head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="stack-rows my-6 rounded-xl border bg-card px-4">
      <table role="table" className="w-full text-left text-sm">
        <caption className="border-b py-3 text-left font-medium">{caption}</caption>
        <thead role="rowgroup" className="text-xs text-muted-foreground">
          <tr role="row">{head.map((name) => <th key={name} role="columnheader" scope="col" className="py-2.5 pr-4 font-normal">{name}</th>)}</tr>
        </thead>
        <tbody role="rowgroup">
          {rows.map(([first, ...rest], index) => (
            <tr key={index} role="row" className="border-t align-top">
              <th role="rowheader" scope="row" className="py-2.5 pr-4 font-medium">{first}</th>
              {rest.map((cell, column) => (
                <td key={column} role="cell" data-label={head[column + 1]} className="py-2.5 pr-4 text-muted-foreground last:pr-0">{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A sum, one line at a time, ending in its result. */
export function Sum({ caption, lines }: { caption: string; lines: { label: string; value: React.ReactNode; total?: boolean }[] }) {
  return (
    <figure className="my-6 rounded-xl border bg-card px-4 py-2 text-sm">
      <figcaption className="border-b py-2 font-medium">{caption}</figcaption>
      <dl className="py-1">
        {lines.map(({ label, value, total }) => (
          <div key={label} className={cn("flex items-baseline justify-between gap-4 py-1.5", total ? "border-t font-semibold" : "text-muted-foreground")}>
            <dt>{label}</dt>
            <dd className="text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
    </figure>
  );
}

export function Source({ href, children }: { href: string; children: React.ReactNode }) {
  return <a href={href} rel="noopener">{children}</a>;
}
