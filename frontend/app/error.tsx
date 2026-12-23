"use client";

import { Card } from "@/components/shared/card";
import { Button } from "@/components/ui/button";

/** Keeps the shell on screen when a page fails, and shows no figures. */
export default function PageError({ reset }: { error: Error; reset: () => void }) {
  return (
    <Card role="alert" className="max-w-2xl">
      <h2 className="font-semibold">This page could not be shown</h2>
      <p className="mt-1 text-sm text-muted-foreground">No figures are shown, because they may be wrong.</p>
      <Button variant="outline" className="mt-4" onClick={reset}>Try again</Button>
    </Card>
  );
}
