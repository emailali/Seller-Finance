"use client";

import Link from "next/link";
import { Card } from "@/components/shared/card";
import { Button } from "@/components/ui/button";

/** For the pages outside the app's own frame. app/(app)/error.tsx keeps that frame on screen. */
export default function PageError({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <Card role="alert" className="w-full max-w-sm p-6">
        <h1 className="text-lg font-semibold tracking-tight">This page could not be shown</h1>
        <p className="mt-1 text-sm text-muted-foreground">Something went wrong in your browser. Trying again often helps.</p>
        <Button className="mt-5 w-full hover:bg-primary-hover" onClick={reset}>Try again</Button>
        <Button asChild variant="outline" className="mt-2 w-full"><Link href="/" prefetch={false}>Go to the front page</Link></Button>
      </Card>
    </main>
  );
}
