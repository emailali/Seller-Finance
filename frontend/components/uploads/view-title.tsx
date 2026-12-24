"use client";

import { useEffect, useRef } from "react";

/** The heading of a view that replaces another one. It takes the focus, so that a screen reader says what happened. */
export function ViewTitle({ id, children }: { id?: string; children: React.ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <h2 ref={heading} id={id} tabIndex={-1} className="text-base font-semibold outline-none">
      {children}
    </h2>
  );
}
