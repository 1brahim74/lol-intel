import { Info } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

/**
 * Honesty banner: which skill-band baseline applies to comparisons. Baselines
 * do not exist yet, so this is an explicit placeholder rather than silence.
 * If a band is ever chosen for the viewer, this is where it is named.
 */
export function BandNoticeBanner() {
  return (
    <Alert>
      <Info />
      <AlertTitle>Skill-band baseline: not available yet</AlertTitle>
      <AlertDescription>
        No skill-band baseline exists yet, so Deep History makes no comparison
        against other players. When baselines land, this notice will name the
        band in use (for example, EUW Gold&ndash;Platinum) and let you override
        it.
      </AlertDescription>
    </Alert>
  );
}
