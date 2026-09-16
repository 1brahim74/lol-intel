"use client";

import { InfoTooltip } from "@/components/InfoTooltip";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { CounterRole } from "@/lib/api";
import { formatSample } from "@/lib/counters";
import { roleLabel } from "@/lib/format";

/**
 * Two different empty states, because they mean different things. No patch at
 * all means the corpus is still collecting and nothing is being withheld; a
 * patch with no rows means this role on this patch had nothing that cleared the
 * floor. Both are answers, not errors.
 */
export function CountersEmpty(
  props:
    | { variant: "no-patch" }
    | {
        variant: "no-rows";
        role: CounterRole;
        patch: string;
        minimumSample: number;
        suppressedMatchups: number;
      }
) {
  if (props.variant === "no-patch") {
    return (
      <Card>
        <CardHeader>
          <CardTitle>No patch is ready to serve yet</CardTitle>
          <CardDescription>
            The counter tables need one whole patch of ranked games in every
            skill band before anything is published.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-2 text-sm text-muted-foreground">
          <p>
            Nothing is wrong with this request. There is simply no patch with
            enough sample behind it yet, so there is no honest number to show.
            This is what the page looks like until the corpus reaches that
            point.
          </p>
          <p>
            Nothing is being hidden either: there is no suppressed matchup count
            to report, because no patch has qualified to be suppressed within.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          No champion cleared the floor in {roleLabel(props.role)}
        </CardTitle>
        <CardDescription>
          On patch {props.patch}, no champion had at least{" "}
          {formatSample(props.minimumSample)} games in every skill band for this
          role.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2 text-sm text-muted-foreground">
        <p>
          {props.suppressedMatchups} matchup
          {props.suppressedMatchups === 1 ? "" : "s"} were withheld by the same
          floor. The patch exists; this slice of it is still too thin to say
          anything about, and a thinly-sampled table would be worse than none.
        </p>
        <p>
          Switching the role, or picking a different enemy champion, asks a
          different question of the same patch.
          <InfoTooltip label="Why the floor is 150 games">
            Below about 150 games in a band, the interval around a win rate is
            wide enough that almost any difference looks real. The floor is per
            band and applies to all three before a champion is shown at all.
          </InfoTooltip>
        </p>
      </CardContent>
    </Card>
  );
}
