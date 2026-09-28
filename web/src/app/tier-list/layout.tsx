import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Tier List · Laning Lab",
  description:
    "Every champion's win rate by skill band, ranked, with how much it moved since the last patch.",
};

export default function TierListLayout({ children }: { children: ReactNode }) {
  return children;
}
