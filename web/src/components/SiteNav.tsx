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
    <nav aria-label="Sections" className="border-b border-border">
      <ul className="flex flex-wrap items-stretch gap-x-5">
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
                  "relative inline-flex min-h-11 items-center gap-2 border-b-2 px-0 text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/60 motion-reduce:transition-none",
                  current
                    ? "border-primary font-semibold text-foreground"
                    : "border-transparent text-muted-foreground hover:border-border hover:text-foreground"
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
