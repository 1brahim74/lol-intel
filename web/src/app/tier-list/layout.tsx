import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "LoL Tier List by Lane, Rank and Server",
  description:
    "League of Legends champion win rates by lane, rank and server, including sample sizes, confidence intervals and movement from the previous patch.",
  alternates: { canonical: "/tier-list" },
};

export default function TierListLayout({ children }: { children: ReactNode }) {
  return children;
}
