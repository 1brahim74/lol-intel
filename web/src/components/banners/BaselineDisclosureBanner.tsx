import { Info } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

/**
 * Honesty banner: any comparison (a later release) is against named benchmark
 * data from the EUW and KR corpus — never phrased as "players at your rank".
 * The component exists now because Phase 6 needs it immediately.
 */
export function BaselineDisclosureBanner() {
  return (
    <Alert>
      <Info />
      <AlertTitle>Comparisons use named benchmarks</AlertTitle>
      <AlertDescription>
        When comparisons arrive in a later release, they are against named
        benchmark data from the EUW and KR corpus — not &ldquo;players at your
        rank&rdquo;. Rank names are not equivalent across regions, so every
        comparison names the region and band it uses, beside the sample size.
      </AlertDescription>
    </Alert>
  );
}
