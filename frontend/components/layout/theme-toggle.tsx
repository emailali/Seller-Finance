"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { navItemClass } from "./sidebar-nav";

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  // Both labels render and CSS picks one, so server and client markup agree.
  return (
    <button
      type="button"
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
      className={navItemClass}
    >
      <span className="contents dark:hidden">
        <Moon className="size-4" aria-hidden /> Switch to dark theme
      </span>
      <span className="hidden dark:contents">
        <Sun className="size-4" aria-hidden /> Switch to light theme
      </span>
    </button>
  );
}
