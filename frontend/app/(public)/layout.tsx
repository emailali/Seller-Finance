import Link from "next/link";
import { ContactDrawer } from "@/components/contact/contact-drawer";
import { InCurrency } from "@/components/shared/money";
import { BrandMark } from "@/components/shared/brand-mark";
import { GUIDES, guidePath } from "@/lib/guides";
import { BRAND } from "@/lib/navigation";
import { HOME, SIGN_IN } from "@/lib/site";

const link = "py-2 underline-offset-4 hover:text-foreground hover:underline";

export default function PublicLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="overflow-x-clip">
      <a href="#main" className="fixed top-2 left-2 z-[60] -translate-y-16 rounded-md bg-primary px-3 py-2 text-sm font-medium text-primary-foreground focus:translate-y-0">
        Skip to content
      </a>
      <header className="sticky top-0 z-40 border-b bg-background/90 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-5 px-4 text-sm text-muted-foreground md:px-6">
          <Link href={HOME} className="mr-auto flex items-center gap-2.5 font-semibold text-foreground"><BrandMark /> {BRAND}</Link>
          <nav aria-label="Main" className="flex gap-5 max-md:hidden">
            <Link href={`${HOME}#sample`} className={link}>Sample</Link>
            <Link href={`${HOME}#safety`} className={link}>Safety</Link>
            <Link href={`${HOME}#pricing`} className={link}>Pricing</Link>
            <Link href="/guides" className={link}>Guides</Link>
          </nav>
          <ContactDrawer source="public-navbar"><button type="button" className={link}>Contact</button></ContactDrawer>
          {/* No prefetch: visitors who only read should not load the app */}
          <Link href={SIGN_IN} prefetch={false} className={link}>Sign in</Link>
        </div>
      </header>

      <main id="main" tabIndex={-1} className="outline-none">
        {/* The examples and guides are about UAE marketplaces */}
        <InCurrency code="AED">{children}</InCurrency>
      </main>

      <footer className="border-t">
        <div className="mx-auto grid max-w-6xl gap-8 px-4 py-10 text-sm text-muted-foreground md:grid-cols-[1fr_auto] md:px-6">
          <nav aria-label="Guides">
            <Link href="/guides" className="inline-block py-1.5 font-medium text-foreground underline-offset-4 hover:underline">Guides</Link>
            <ul>
              {GUIDES.map(({ slug, title }) => (
                <li key={slug}><Link href={guidePath(slug)} className={`inline-block ${link}`}>{title}</Link></li>
              ))}
            </ul>
          </nav>
          <div className="flex gap-5 md:justify-end">
            <ContactDrawer source="public-footer"><button type="button" className={`h-fit ${link}`}>Contact us</button></ContactDrawer>
            <Link href={SIGN_IN} prefetch={false} className={`h-fit ${link}`}>Sign in</Link>
          </div>
          <p className="max-w-lg text-xs md:col-span-2">
            {BRAND} is independent. It is not part of, or endorsed by, Amazon or Noon. Their names belong to them.
          </p>
        </div>
      </footer>
    </div>
  );
}
