import type { Metadata } from "next";
import Link from "next/link";
import { Card } from "@/components/shared/card";

export const metadata: Metadata = { title: "Page not found" };

/** Next.js's default 404 sets its own body colours, which breaks the dark theme. */
export default function NotFound() {
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <Card className="w-full max-w-md">
        <h1 className="font-semibold">There is no page at this address</h1>
        <Link href="/" className="mt-2 inline-block text-sm font-medium text-primary-ink underline underline-offset-4">
          Go to the front page
        </Link>
      </Card>
    </main>
  );
}
