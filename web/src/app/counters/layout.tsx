import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Counter Finder · Laning Lab",
  description:
    "Which champions beat a lane opponent, with the patch, the games behind every number and a 95% confidence interval.",
};

export default function CountersLayout({ children }: { children: ReactNode }) {
  return children;
}
