import type { Metadata } from "next";
import Link from "next/link";
import { Card } from "@/components/shared/card";

export const metadata: Metadata = { title: "Page not found" };

/** Next.js's default 404 sets its own body colours, which breaks the dark theme. */
export default function NotFound() {
  return (
    <Card className="max-w-2xl">
      <h2 className="font-semibold">There is no page at this address</h2>
      <Link href="/" className="mt-2 inline-block text-sm font-medium text-primary-ink underline underline-offset-4">
        Go to Overview
      </Link>
    </Card>
  );
}
