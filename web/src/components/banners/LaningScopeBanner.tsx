import { Info } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

/**
 * Honesty banner: the detailed laning report (a later release) covers TOP and
 * MIDDLE only. Deep History is not restricted — it shows every role, so this
 * banner explains the future scope without disabling anything on this page.
 */
export function LaningScopeBanner() {
  return (
    <Alert>
      <Info />
      <AlertTitle>Laning report covers Top and Middle only</AlertTitle>
      <AlertDescription>
        The detailed laning report, coming in a later release, is built from TOP
        and MIDDLE lane matchups. Deep History below shows every role you
        played, so no role is hidden or disabled here.
      </AlertDescription>
    </Alert>
  );
}
