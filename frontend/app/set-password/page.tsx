import type { Metadata } from "next";
import { SetPassword } from "@/components/session/set-password";

export const metadata: Metadata = {
  title: "Choose your password",
  robots: { index: false, follow: false },
};

/** Where the link in an email leads. */
export default function SetPasswordPage() {
  return <SetPassword />;
}
