import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "LoL Counter Picks by Lane and Rank",
  description:
    "Find League of Legends lane counter picks with patch, rank band, game sample and 95% confidence interval shown for every result.",
  alternates: { canonical: "/counters" },
  openGraph: {
    title: "LoL Counter Picks by Lane and Rank",
    description:
      "Measured lane counters with rank bands, sample sizes and confidence intervals.",
    url: "/counters",
  },
};

export default function CountersLayout({ children }: { children: ReactNode }) {
  return children;
}
