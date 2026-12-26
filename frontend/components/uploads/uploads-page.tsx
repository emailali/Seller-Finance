"use client";

import { useSearchParams } from "next/navigation";
import { Uploads } from "./uploads";

/** `?result=<upload id>` opens one saved upload, which is how Analytics links to the details of a statement. */
export function UploadsPage() {
  const id = useSearchParams().get("result") ?? undefined;
  return <Uploads key={id} openId={id} />;
}
