"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "cn";

const NAV_LINKS = [
  {
    href: "/",
    label: "Deep History",
    description: "one Riot ID at a time",
  },
  {
    href: "/counters",
    label: "Counter Finder",
    description: "compare lane matchups",
  },
  {
    href: "/tier-list",
    label: "Tier List",
    description: "ranked win rates by band",
  },
  {
    href: "/methodology",
    label: "Methodology",
    description: "how the numbers are made",
  },
] as const;

/**
 * The only navigation on the site: every view that exists. Kept as one
 * component so every page describes the same set of destinations.
 */
export function SiteNav() {
  const pathname = usePathname();

  return (
    <nav aria-label="Sections" className="border-b pb-3">
      <ul className="flex flex-wrap items-center gap-1">
        {NAV_LINKS.map((link) => {
          const current =
            link.href === "/"
              ? pathname === "/"
              : pathname === link.href || pathname.startsWith(`${link.href}/`);

          return (
            <li key={link.href}>
              <Link
                href={link.href}
                aria-current={current ? "page" : undefined}
                className={cn(
                  "inline-flex items-baseline gap-2 rounded-lg px-3 py-1.5 text-sm transition-colors outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 motion-reduce:transition-none",
                  current
                    ? "bg-muted font-medium text-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                <span>{link.label}</span>
                <span className="hidden text-xs text-muted-foreground sm:inline">
                  {link.description}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
