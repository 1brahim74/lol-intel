import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";

import { TooltipProvider } from "@/components/ui/tooltip";
import { WebVitalsReporter } from "@/components/WebVitalsReporter";

import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  metadataBase: new URL("https://laninglab.com"),
  title: {
    default: "Laning Lab – LoL Tier Lists, Counters, Builds & Player History",
    template: "%s | Laning Lab",
  },
  description:
    "Independent League of Legends statistics with lane-specific tier lists, counter picks, measured builds, runes, confidence intervals and player history.",
  alternates: { canonical: "/" },
  applicationName: "Laning Lab",
  category: "games",
  openGraph: {
    type: "website",
    siteName: "Laning Lab",
    url: "/",
    title: "Laning Lab – Evidence-based League of Legends statistics",
    description:
      "Lane-specific LoL tier lists, counter picks, builds and runes with sample sizes and confidence intervals.",
  },
  twitter: {
    card: "summary_large_image",
    title: "Laning Lab – Evidence-based League of Legends statistics",
    description:
      "LoL tier lists, counters, builds and runes with sample sizes and confidence intervals.",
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
  url: "https://laninglab.com/",
  description:
    "Independent League of Legends statistics with transparent samples and confidence intervals.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      // Dark theme by default. shadcn/ui is the design; no custom theming.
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
      </body>
    </html>
  );
}
