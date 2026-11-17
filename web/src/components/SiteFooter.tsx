import Link from "next/link";

import { CookieSettingsButton } from "@/components/CookieConsent";
import { ADS_SITE_LINKED } from "@/lib/ads";

const LEGAL_LINKS = [
  ["About", "/about"],
  ["Contact", "/contact"],
  ["Privacy", "/privacy"],
  ["Terms", "/terms"],
  ["Cookies", "/cookies"],
  ["Data rights", "/data-rights"],
  ["Licences", "/licenses"],
] as const;

export function SiteFooter() {
  return (
    <footer className="mt-14 border-t border-border bg-background">
      <div className="mx-auto grid w-full max-w-6xl gap-7 px-4 py-8 text-xs leading-5 text-muted-foreground sm:px-6 lg:grid-cols-[1fr_auto]">
        <div className="max-w-3xl space-y-3">
          <p className="font-semibold text-foreground">Laning Lab</p>
          <p>
            Laning Lab isn&apos;t endorsed by Riot Games and doesn&apos;t reflect the
            views or opinions of Riot Games or anyone officially involved in
            producing or managing Riot Games properties. Riot Games, and all
            associated properties are trademarks or registered trademarks of
            Riot Games, Inc.
          </p>
          <p>
            {ADS_SITE_LINKED
              ? "The service is free and supported by a few labelled ads at the sides of wide screens. It has no paid plan, checkout, or sponsored ranking."
              : "The service is currently free. It has no paid plan, checkout, sponsored ranking, or user reviews."}
          </p>
        </div>
        <nav aria-label="Legal and privacy" className="lg:text-right">
          <ul className="grid grid-cols-2 gap-x-5 gap-y-2 sm:grid-cols-3 lg:grid-cols-2">
            {LEGAL_LINKS.map(([label, href]) => (
              <li key={href}>
                <Link href={href} className="underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  {label}
                </Link>
              </li>
            ))}
            <li><CookieSettingsButton /></li>
          </ul>
        </nav>
      </div>
    </footer>
  );
}
