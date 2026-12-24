import {
  ChartLine, LayoutDashboard, Lightbulb, Package, Receipt, Scale, UploadCloud, type LucideIcon,
} from "lucide-react";

/** Working name. Change it here and it updates everywhere. */
export const BRAND = "Seller Ledger";

export interface NavLink {
  href: string;
  label: string;
  title: string;
  icon: LucideIcon;
}

export const NAV_LINKS: NavLink[] = [
  { href: "/", label: "Overview", title: "Overview", icon: LayoutDashboard },
  { href: "/analytics", label: "Analytics", title: "Analytics", icon: ChartLine },
  { href: "/uploads", label: "Uploads & Rebuild", title: "Uploads & Rebuild", icon: UploadCloud },
  { href: "/payouts", label: "Payouts & Reconciliation", title: "Payouts & Reconciliation", icon: Scale },
  { href: "/fees", label: "Fees & Refunds", title: "Fees & Refunds", icon: Receipt },
  { href: "/products", label: "Products / SKUs", title: "Products / SKUs", icon: Package },
  { href: "/advisor", label: "Advisor & Review", title: "Advisor & Review", icon: Lightbulb },
];

export function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
