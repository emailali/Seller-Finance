import type { Metadata } from "next";
import { Uploads } from "@/components/uploads/uploads";

export const metadata: Metadata = { title: "Uploads & Rebuild" };

/** `?result=<upload id>` opens one saved upload, which is how Analytics links to the details of a statement. */
export default async function Page({ searchParams }: {
  searchParams: Promise<{ result?: string | string[] }>;
}) {
  const { result } = await searchParams;
  const id = typeof result === "string" ? result : undefined;
  return <Uploads key={id} openId={id} />;
}
