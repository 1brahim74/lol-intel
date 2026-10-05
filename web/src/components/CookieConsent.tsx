"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { ADS_ENABLED } from "@/lib/ads";
import {
  OPEN_CONSENT_EVENT,
  readPrivacyConsent,
  savePrivacyConsent,
} from "@/lib/privacy-consent";

export function CookieConsent() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    queueMicrotask(() => setOpen(readPrivacyConsent() === null));
    const show = () => setOpen(true);
    window.addEventListener(OPEN_CONSENT_EVENT, show);
    return () => window.removeEventListener(OPEN_CONSENT_EVENT, show);
  }, []);

  if (!open) return null;

  function decide(performance: boolean) {
    savePrivacyConsent(performance);
    setOpen(false);
  }

  return (
    <aside
      aria-label="Privacy choices"
      className="fixed inset-x-3 bottom-3 z-50 mx-auto max-w-3xl border border-border bg-card p-4 shadow-[0_18px_60px_rgba(0,0,0,0.45)] sm:p-5"
    >
      <div className="grid gap-4 md:grid-cols-[1fr_auto] md:items-end">
        <div className="space-y-2">
          <h2 className="text-base font-semibold">Choose performance measurement</h2>
          <p className="max-w-2xl text-sm leading-6 text-muted-foreground">
            {ADS_ENABLED ? "Ads are served by Google, which asks separately where the law requires it." : "Laning Lab does not use advertising cookies."} With your permission,
            it records anonymous page-performance measurements such as loading
            speed and layout stability. Choosing necessary only keeps those
            measurements off. Your choice is saved in this browser.
          </p>
          <p className="text-xs text-muted-foreground">
            Read the <Link href="/cookies" className="text-foreground underline underline-offset-4">cookie policy</Link> and <Link href="/privacy" className="text-foreground underline underline-offset-4">privacy policy</Link>.
          </p>
        </div>
        <div className="flex flex-col gap-2 sm:flex-row md:flex-col">
          <Button type="button" variant="outline" onClick={() => decide(false)}>
            Use necessary only
          </Button>
          <Button type="button" onClick={() => decide(true)}>
            Allow performance data
          </Button>
        </div>
      </div>
    </aside>
  );
}

export function CookieSettingsButton() {
  return (
    <button
      type="button"
      className="text-left underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      onClick={() => window.dispatchEvent(new Event(OPEN_CONSENT_EVENT))}
    >
      Privacy choices
    </button>
  );
}
