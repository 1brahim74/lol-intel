"use client";

import { useReportWebVitals } from "next/web-vitals";

import { readPrivacyConsent } from "@/lib/privacy-consent";

const REPORTED = new Set(["LCP", "INP", "CLS"]);

export function WebVitalsReporter() {
  useReportWebVitals((metric) => {
    if (!REPORTED.has(metric.name)) return;
    if (readPrivacyConsent()?.performance !== true) return;
    const payload = JSON.stringify({
      metric: metric.name,
      value: metric.value,
      rating: metric.rating,
      path: window.location.pathname.slice(0, 200) || "/",
    });
    const body = new Blob([payload], { type: "application/json" });
    navigator.sendBeacon("/api/v1/metrics/web-vitals", body);
  });
  return null;
}
