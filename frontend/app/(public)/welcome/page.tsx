import { Check, Clock } from "lucide-react";
import Link from "next/link";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ContactDrawer } from "@/components/contact/contact-drawer";
import { LeadForm } from "@/components/contact/lead-form";
import { GuideList } from "@/components/public/guide-page";
import { FrontPageAddress } from "@/components/public/front-page-address";
import { JsonLd } from "@/components/public/json-ld";
import { Money } from "@/components/shared/money";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { FAQ } from "@/components/welcome/faq";
import { LedgerTape } from "@/components/welcome/ledger-tape";
import { SampleExplorer } from "@/components/welcome/sample-explorer";
import { guidePath } from "@/lib/guides";
import { formatAmount } from "@/lib/money";
import { BRAND, PAYOUT_CHECK } from "@/lib/navigation";
import { SAMPLE, SAMPLE_FILE, sampleRows } from "@/lib/sample";
import { application, organization, publicMetadata, website } from "@/lib/seo";
import { HOME, PLANS } from "@/lib/site";

const DESCRIPTION =
  `See every fee, refund and VAT dirham between your Amazon.ae and Noon sales and your bank. ${BRAND} holds unclear rows for you and never guesses.`;

export const metadata = publicMetadata(HOME, `${BRAND}: Amazon.ae and Noon payout reconciliation`, DESCRIPTION);

const TEARDOWNS = [
  {
    title: "The commission that crept up",
    text: "Five sales of one product paid 15%. The sixth paid 20%. The app compares each sale with your own usual rate and lists the odd one, so you can ask the marketplace about it.",
    label: "Charged above the usual rate", amount: "10.00",
  },
  {
    title: "The deposit that came in short",
    text: "The statement said 8,214.60. The bank showed 8,190.60. You type in what arrived, and the difference stays in front of you until you clear it up.",
    label: "Missing at the bank", amount: "24.00",
  },
  {
    title: "The stock that was counted twice",
    text: "A supplier invoice typed in as an expense takes the same stock off twice, once now and once as product cost. The app notices the wording and asks first.",
    label: "Kept out of expenses", amount: "3,600.00",
  },
];

const STEPS = [
  { title: "Upload your reports", text: "Drop in the CSV or Excel files you already download. One bad file does not stop the others." },
  { title: "Look at what is held", text: "Everything with a clear amount is added up. A row that makes no sense waits in one list, with the reason next to it." },
  { title: "Match it to your bank", text: "Enter what arrived. You see which payouts agree, which differ and which are still on the way." },
];

const TODAY = [
  "You upload files. We never ask for a marketplace password or an API key.",
  "Buyer names, phone numbers, emails and addresses are dropped while a file is read. They are never saved as records.",
  "Every seller’s records are kept apart in the database itself, not only on the screen.",
  "On our test system, each uploaded file is deleted once its figures are saved, and after 24 hours at the latest.",
];
const FIRST = [
  "We plan to hold your real files to the same 24-hour limit.",
  "Report formats are checked against live Amazon.ae and Noon exports first.",
];

const VAT_TIERS = [
  { name: "Reported", text: "The marketplace states the VAT in its report." },
  { name: "Checked", text: "The amount agrees with a tax invoice you uploaded." },
  { name: "Range", text: "Nothing states it, so you see the lowest and highest it can be." },
];

const more = "mt-3 inline-block py-1.5 text-sm font-medium underline underline-offset-4";

export default function Page() {
  const rows = sampleRows(readFileSync(join(process.cwd(), "public", SAMPLE_FILE), "utf8"));
  const questions = {
    "@type": "FAQPage",
    mainEntity: FAQ.map(({ q, a }) => ({ "@type": "Question", name: q, acceptedAnswer: { "@type": "Answer", text: a } })),
  };
  return (
    <>
      <FrontPageAddress />
      <JsonLd graph={[website, organization, application(DESCRIPTION), questions]} />
      <section className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-4 py-14 md:px-6 md:py-20 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <div>
          <h1 className="text-lg font-semibold text-primary-ink">Amazon.ae and Noon payout reconciliation for UAE sellers</h1>
          <p className="mt-3 text-[clamp(2.1rem,5.2vw,3.6rem)] leading-[1.06] font-semibold tracking-tight text-balance">
            <span className="sm:block">You sold <span className="num">{formatAmount(SAMPLE.gross_sales)}</span>.</span>{" "}
            <span className="sm:block">The bank got <span className="num">{formatAmount(SAMPLE.stated_total)}</span>.</span>{" "}
            <span className="sm:block">Where did the rest go?</span>
          </p>
          <p className="mt-5 max-w-xl text-lg leading-relaxed text-muted-foreground">
            {BRAND} reads your Amazon.ae and Noon reports and accounts for every dirham between the sale and your bank.
            What it cannot explain, it shows you. It never guesses.
          </p>
          <div className="mt-7 flex flex-wrap items-center gap-x-5 gap-y-3">
            <TactileButton href="#invitation" size="lg" className="hover:bg-primary-hover">Ask for an invitation</TactileButton>
            <a href="#sample" className="py-1.5 text-sm font-medium underline underline-offset-4">Try it on a sample file</a>
          </div>
          <ul className="mt-7 flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted-foreground">
            {["Your own private workspace", "No other seller can see your reports", "Small savings add up, month after month"].map((text) => (
              <li key={text} className="flex items-center gap-1.5"><Check className="size-4 text-primary-ink" aria-hidden /> {text}</li>
            ))}
          </ul>
        </div>
        <LedgerTape report={SAMPLE} />
      </section>

      <section id="sample" className="scroll-mt-16 border-t bg-card/40">
        <div className="mx-auto max-w-6xl px-4 py-14 md:px-6 md:py-18">
          <h2 className="mb-6 text-2xl font-semibold tracking-tight md:text-3xl">Take the same statement apart yourself</h2>
          <SampleExplorer report={SAMPLE} rows={rows} />
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-14 md:px-6 md:py-18">
        <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">Three quiet ways money goes missing</h2>
        <div className="mt-6 grid gap-4 md:grid-cols-3">
          {TEARDOWNS.map(({ title, text, label, amount }) => (
            <article key={title} className="flex flex-col rounded-xl border bg-card p-5">
              <div className="flex items-start justify-between gap-3">
                <h3 className="font-semibold">{title}</h3>
                <span className="rounded-md border border-dashed px-1.5 py-0.5 text-xs font-medium text-muted-foreground">Example</span>
              </div>
              <p className="mt-2 mb-5 text-sm leading-relaxed text-muted-foreground">{text}</p>
              <p className="mt-auto flex items-baseline justify-between gap-3 border-t border-dashed pt-3 text-xs text-muted-foreground">
                {label} <Money value={amount.replace(",", "")} className="text-base font-semibold text-foreground" />
              </p>
            </article>
          ))}
        </div>
      </section>

      <section className="border-t">
        <div className="mx-auto max-w-6xl px-4 py-14 md:px-6 md:py-18">
          <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">Marketplace payout reconciliation in three steps</h2>
          <ol className="mt-6 grid gap-6 md:grid-cols-3">
            {STEPS.map(({ title, text }, index) => (
              <li key={title} className="border-t-2 border-primary/60 pt-4">
                <h3 className="font-semibold"><span className="num mr-2 text-primary-ink">{index + 1}</span>{title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{text}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="border-t">
        <div className="mx-auto max-w-6xl px-4 py-14 md:px-6 md:py-18">
          <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">{PAYOUT_CHECK}, held rows and UAE VAT, without guesses</h2>
          <div className="mt-6 grid gap-10 lg:grid-cols-3">
            <div>
              <h3 className="font-semibold">{PAYOUT_CHECK} checks the file against the payout</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                It adds up every row of your CSV, held ones included, and compares the result with the payout the report states and
                the amount you enter from your bank. In the sample above, it finds <Money value={SAMPLE.difference} className="text-foreground" />{" "}
                that no row explains.
              </p>
              <Link href={guidePath("amazon-ae-settlement-reconciliation")} className={more}>How to do this check by hand</Link>
            </div>
            <div>
              <h3 className="font-semibold">A held row waits for you</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                A row that contradicts itself, or has no readable amount, goes into a list with the reason. It is in no total until
                you accept, correct or skip it, and your decision stays on record.
              </p>
              <Link href={guidePath("seller-ledger")} className={more}>What a seller ledger is, and where held rows fit in</Link>
            </div>
            <div>
              <h3 className="font-semibold">VAT comes in three tiers</h3>
              <dl className="mt-2 space-y-2 text-sm leading-relaxed text-muted-foreground">
                {VAT_TIERS.map(({ name, text }) => (
                  <div key={name} className="grid grid-cols-[5.5rem_1fr]"><dt className="font-medium text-foreground">{name}</dt><dd>{text}</dd></div>
                ))}
              </dl>
              <Link href={guidePath("uae-vat-marketplace-sellers")} className={more}>How to read UAE VAT in your marketplace reports</Link>
            </div>
          </div>
        </div>
      </section>

      <section id="safety" className="scroll-mt-16 border-t bg-card/40">
        <div className="mx-auto max-w-6xl px-4 py-14 md:px-6 md:py-18">
          <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">What happens to your files</h2>
          <div className="mt-6 grid gap-8 md:grid-cols-2">
            <Promises title="How it works today" icon={<Check className="mt-0.5 size-4 shrink-0 text-primary-ink" aria-hidden />} items={TODAY} />
            <Promises title="Before your first real file" icon={<Clock className="mt-0.5 size-4 shrink-0 text-status-estimated" aria-hidden />} items={FIRST} />
          </div>
        </div>
      </section>

      <section id="pricing" className="mx-auto max-w-6xl scroll-mt-16 px-4 py-14 md:px-6 md:py-18">
        <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">Pricing</h2>
        <div className="mt-6 grid divide-y rounded-xl border bg-card md:grid-cols-3 md:divide-x md:divide-y-0">
          {PLANS.map(({ name, line: text }) => (
            <div key={name} className="flex flex-col p-6">
              <h3 className="text-sm font-medium text-muted-foreground">{name}</h3>
              <p className="mt-2 mb-6 text-xl leading-snug font-semibold tracking-tight text-balance">{text}</p>
              <ContactDrawer source={`pricing-${name.toLowerCase()}`} notes={`I would like to know more about the ${name} package.\n\n`}>
                <Button variant="outline" className="mt-auto w-fit">Ask about {name}</Button>
              </ContactDrawer>
            </div>
          ))}
        </div>
        <p className="mt-3 text-sm text-muted-foreground">Tailored to your store volume — lock in your founding rate before anything is billed.</p>
      </section>

      <section id="questions" className="scroll-mt-16 border-t">
        <div className="mx-auto max-w-3xl px-4 py-14 md:px-6 md:py-18">
          <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">Questions sellers ask</h2>
          <div className="mt-6 divide-y border-y">
            {FAQ.map(({ q, a }) => (
              <details key={q} className="group py-4">
                <summary className="flex cursor-pointer list-none items-start justify-between gap-4 font-medium [&::-webkit-details-marker]:hidden">
                  {q}
                  <span aria-hidden className="num text-muted-foreground transition-transform group-open:rotate-45">+</span>
                </summary>
                <p className="mt-2 max-w-2xl text-sm leading-relaxed text-muted-foreground">{a}</p>
              </details>
            ))}
          </div>
        </div>
      </section>

      <section className="border-t">
        <div className="mx-auto max-w-3xl px-4 py-14 md:px-6 md:py-18">
          <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">Do it by hand first, if you like</h2>
          <p className="mt-3 leading-relaxed text-muted-foreground">These guides show every step on example figures. They are free, and you need no account.</p>
          <GuideList className="mt-6" />
        </div>
      </section>

      <section id="invitation" className="scroll-mt-16 border-t bg-card/40">
        <div className="mx-auto grid max-w-6xl gap-8 px-4 py-14 md:px-6 md:py-20 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
          <div>
            <h2 className="text-2xl font-semibold tracking-tight text-balance md:text-3xl">Find out where yours went</h2>
            <p className="mt-3 max-w-md leading-relaxed text-muted-foreground">
              Accounts are by invitation. Tell us where you sell, and we write back when your place is ready.
            </p>
          </div>
          <LeadForm source="welcome" submitLabel="Ask for an invitation" className="relative rounded-xl border bg-card p-5 md:p-6" />
        </div>
      </section>
    </>
  );
}

function Promises({ title, icon, items }: { title: string; icon: React.ReactNode; items: string[] }) {
  return (
    <div>
      <h3 className="font-semibold">{title}</h3>
      <ul className="mt-3 space-y-3 text-sm leading-relaxed text-muted-foreground">
        {items.map((item) => <li key={item} className="flex gap-2.5">{icon}<span>{item}</span></li>)}
      </ul>
    </div>
  );
}
