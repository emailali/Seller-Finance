import type { Metadata } from "next";
import Link from "next/link";
import { BrandMark } from "@/components/shared/brand-mark";
import { Card } from "@/components/shared/card";
import { Button } from "@/components/ui/button";
import { BRAND } from "@/lib/navigation";

export const metadata: Metadata = { title: "Page not found" };

/** Next.js's default 404 sets its own body colours, which breaks the dark theme. */
export default function NotFound() {
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-5 flex items-center justify-center gap-2.5">
          <BrandMark />
          <p className="font-semibold">{BRAND}</p>
        </div>
        <Card className="p-6">
          <h1 className="text-lg font-semibold tracking-tight">There is no page at this address</h1>
          <p className="mt-1 text-sm text-muted-foreground">The address may have a typing mistake, or the page is gone.</p>
          {/* On the app's address this opens the app, and on the public one the public page. */}
          <Button asChild className="mt-5 w-full hover:bg-primary-hover"><Link href="/" prefetch={false}>Go to the front page</Link></Button>
          <Button asChild variant="outline" className="mt-2 w-full"><Link href="/guides" prefetch={false}>Read the guides</Link></Button>
        </Card>
      </div>
    </main>
  );
}
