import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";

import { TooltipProvider } from "@/components/ui/tooltip";
import { CookieConsent } from "@/components/CookieConsent";
import { SiteFooter } from "@/components/SiteFooter";
import { WebVitalsReporter } from "@/components/WebVitalsReporter";

import "./globals.css";
import { ADSENSE_CLIENT } from "@/lib/ads";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  // AdSense site verification; present only once a publisher id is configured.
  ...(ADSENSE_CLIENT ? { other: { "google-adsense-account": ADSENSE_CLIENT } } : {}),
  metadataBase: new URL("https://laning.gg"),
  title: {
    default: "LoL Stats, Tier Lists, Counters & Builds | Laning Lab",
    template: "%s | Laning Lab",
  },
  description:
    "Free League of Legends stats by patch, lane, rank and server. Explore LoL tier lists, counter picks, champion builds, runes and player match history.",
  alternates: { canonical: "/" },
  applicationName: "Laning Lab",
  category: "games",
  openGraph: {
    type: "website",
    siteName: "Laning Lab",
    url: "/",
    title: "LoL Stats, Tier Lists, Counters & Builds | Laning Lab",
    description:
      "League of Legends stats by patch, lane, rank and server, with tier lists, counters, builds, runes and player history.",
  },
  twitter: {
    card: "summary_large_image",
    title: "LoL Stats, Tier Lists, Counters & Builds | Laning Lab",
    description:
      "League of Legends stats with tier lists, counters, builds, runes and player history.",
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      "max-image-preview": "large",
      "max-snippet": -1,
      "max-video-preview": -1,
    },
  },
};

const websiteStructuredData = {
  "@context": "https://schema.org",
  "@type": "WebSite",
  name: "Laning Lab",
  alternateName: ["Laning Lab LoL Stats", "LaningLab"],
  url: "https://laning.gg/",
  inLanguage: "en",
  description:
    "League of Legends statistics with tier lists, counter picks, champion builds, runes, player history, transparent samples and confidence intervals.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`dark ${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <WebVitalsReporter />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify(websiteStructuredData),
          }}
        />
        <TooltipProvider>{children}</TooltipProvider>
        <SiteFooter />
        <CookieConsent />
      </body>
    </html>
  );
}
