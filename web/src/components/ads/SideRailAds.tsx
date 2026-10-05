"use client";

import { useEffect, useState } from "react";

import { ADS_ENABLED, ADSENSE_CLIENT, ADSENSE_SIDE_SLOT } from "@/lib/ads";

// Rails only appear when the gutter beside the 56rem content column can hold
// a 160px unit with margin. They are position: fixed, so they never move or
// cover page content, and narrower screens never download the ad script.
const WIDE_ENOUGH = "(min-width: 1360px)";
const SCRIPT_ID = "adsbygoogle-js";

declare global {
  interface Window {
    adsbygoogle?: unknown[];
  }
}

function loadScript() {
  if (document.getElementById(SCRIPT_ID)) return;
  const script = document.createElement("script");
  script.id = SCRIPT_ID;
  script.async = true;
  script.crossOrigin = "anonymous";
  script.src = `https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=${ADSENSE_CLIENT}`;
  document.head.appendChild(script);
}

function Rail({ side, hidden }: { side: "left" | "right"; hidden: boolean }) {
  useEffect(() => {
    try {
      (window.adsbygoogle = window.adsbygoogle || []).push({});
    } catch {
      // A blocked or failed ad must never break the page.
    }
  }, []);

  return (
    <aside
      aria-label="Advertisement"
      // AdSense marks a slot it could not fill; drop the whole rail then.
      className={`fixed top-24 z-0 w-40 has-[[data-ad-status=unfilled]]:hidden ${hidden ? "invisible" : ""}`}
      style={{ [side]: "calc((100vw - 56rem) / 4 - 5rem)" }}
    >
      <p className="mb-1 text-center text-[10px] uppercase tracking-widest text-muted-foreground/70">Advertisement</p>
      <ins
        className="adsbygoogle"
        style={{ display: "block", width: 160, height: 600 }}
        data-ad-client={ADSENSE_CLIENT}
        data-ad-slot={ADSENSE_SIDE_SLOT}
      />
    </aside>
  );
}

export function SideRailAds() {
  const [wide, setWide] = useState(false);

  useEffect(() => {
    if (!ADS_ENABLED) return;
    const query = window.matchMedia(WIDE_ENOUGH);
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (wide) loadScript();
  }, [wide]);

  // The footer is wider than the content column, so fixed rails would sit on
  // top of it. Hide them (without unloading the ads) while it is on screen.
  const [footerVisible, setFooterVisible] = useState(false);
  useEffect(() => {
    const footer = document.querySelector("footer");
    if (!wide || !footer) return;
    const observer = new IntersectionObserver(([entry]) => setFooterVisible(entry.isIntersecting));
    observer.observe(footer);
    return () => observer.disconnect();
  }, [wide]);

  if (!ADS_ENABLED || !wide) return null;
  return (
    <>
      <Rail side="left" hidden={footerVisible} />
      <Rail side="right" hidden={footerVisible} />
    </>
  );
}
