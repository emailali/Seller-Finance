import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { AuthLinkCatcher } from "@/components/session/auth-link-catcher";
import { Theme } from "@/components/theme";
import { BRAND } from "@/lib/navigation";
import { SITE_URL } from "@/lib/site";
import "./globals.css";

const inter = Inter({ variable: "--font-inter", subsets: ["latin"] });
const jetbrains = JetBrains_Mono({ variable: "--font-jetbrains", subsets: ["latin"] });

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: BRAND, template: `%s | ${BRAND}` },
  description: "Reconcile Amazon.ae and Noon sales, fees and payouts, in the currency of your reports.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`dark ${inter.variable} ${jetbrains.variable} antialiased`}
      suppressHydrationWarning
    >
      <body>
        <AuthLinkCatcher />
        <Theme>{children}</Theme>
      </body>
    </html>
  );
}
