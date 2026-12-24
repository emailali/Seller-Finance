import type { Metadata } from "next";
import { Uploads } from "@/components/uploads/uploads";

export const metadata: Metadata = { title: "Uploads & Rebuild" };

export default function Page() {
  return <Uploads />;
}
