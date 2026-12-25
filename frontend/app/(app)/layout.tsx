import type { Metadata } from "next";
import { SidebarLayout } from "@/components/layout/sidebar-layout";
import { Providers } from "@/components/providers";

export const metadata: Metadata = {
  title: "Overview",
  // Behind a sign-in. Only the public page belongs in a search engine.
  robots: { index: false, follow: false },
};

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <Providers>
      <SidebarLayout>{children}</SidebarLayout>
    </Providers>
  );
}
