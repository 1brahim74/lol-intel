"use client";

import { useEffect, useState } from "react";

import { ItemTimeline } from "@/components/counters/ItemTimeline";
import { Button } from "@/components/ui/button";
import {
  getMatchupGuide,
  type CounterBand,
  type CounterRole,
  type MatchupGuide as Guide,
  type MatchupLaningPlanEntry,
  type MatchupRuneAsset,
} from "@/lib/api";

function Item({ item }: { item: { name: string; id: number | null } }) {
  return (
    <div className="flex min-w-18 flex-col items-center gap-1 text-center text-[11px] text-muted-foreground">
      {item.id ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          className="h-10 w-10 rounded-md ring-1 ring-foreground/15"
          src={`/item-art/${item.id}.png`}
          alt={item.name}
          onError={(event) => {
            event.currentTarget.onerror = null;
            event.currentTarget.src = "/item-art/missing.svg";
          }}
        />
      ) : (
        <div className="flex h-10 w-10 items-center justify-center rounded-md bg-muted text-lg">?</div>
      )}
      <span>{item.name}</span>
    </div>
  );
}

function Rune({ rune, tree = false }: { rune: MatchupRuneAsset; tree?: boolean }) {
  return (
    <div className="flex min-w-14 flex-col items-center gap-1 text-center text-[11px] text-muted-foreground">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        className={tree ? "h-8 w-8 object-contain opacity-80" : "h-9 w-9 rounded-full ring-1 ring-foreground/15"}
        src={`/rune-art/${rune.id}.png`}
        alt={rune.name}
      />
      <span>{rune.name}</span>
    </div>
  );
}

function RuneRow({ style, runes }: { style: MatchupRuneAsset | null; runes: MatchupRuneAsset[] }) {
  return (
    <div className="flex flex-wrap items-start gap-3">
      {style ? <Rune rune={style} tree /> : null}
      {runes.map((rune) => <Rune key={rune.id} rune={rune} />)}
    </div>
  );
}

/** A build is three full items; the sixth slot rule stops the diagram there. */
const MAX_DIAGRAM_ITEMS = 3;

function ComponentPath({ guide }: { guide: Guide }) {
  // Stop at three full items, plus boots: the situational anti-heal group is a
  // fourth item and already has its own section below, so it is not repeated here.
  const allGroups = guide.component_path?.groups ?? [];
  const boots = allGroups.filter((group) => group.label === "Boots");
  const core = allGroups
    .filter((group) => group.label !== "Boots" && !group.situational)
    .slice(0, MAX_DIAGRAM_ITEMS);
  const groups = [...core, ...boots];
  if (groups.length === 0) return null;
  const source = guide.component_path.source === "high_pair"
    ? "The completed items come from this high-rank matchup."
    : guide.component_path.source === "high_champion"
      ? "The completed items come from the champion's common high-rank builds."
      : "The completed items come from the reviewed matchup guide.";
  return (
    <div>
      <p className="text-xs font-medium uppercase text-muted-foreground">Component path</p>
      <div className="mt-2 space-y-3 rounded-lg border bg-background/40 p-3">
        {groups.map((group) => (
          <div key={`${group.label}-${group.target.id}`} className="space-y-1.5">
            <p className="text-xs font-medium text-muted-foreground">
              {group.label}{group.situational ? " · buy only when healing is deciding the lane" : ""}
            </p>
            <div className="flex flex-wrap items-start gap-2">
              {group.components.map((item, index) => (
                <div key={`${item.id}-${item.name}`} className="flex items-start gap-2">
                  <Item item={item} />
                  {index < group.components.length - 1 ? <span className="mt-3 text-muted-foreground">+</span> : null}
                </div>
              ))}
              {group.components.length > 0 ? <span className="mt-3 text-muted-foreground">→</span> : null}
              <Item item={group.target} />
            </div>
          </div>
        ))}
        <p className="text-[11px] text-muted-foreground">{source} Component choices can shift with recall gold, but every group shows the current item recipe.</p>
      </div>
    </div>
  );
}

function sourceLabel(guide: Guide): string {
  if (guide.runes.source === "high_pair") {
    return `Most common complete high-rank pair page${guide.runes.sample_n ? ` · ${guide.runes.sample_n} games` : ""}`;
  }
  if (guide.runes.source === "spreadsheet_with_pair_fill") {
    return `Reviewed spreadsheet, with missing icons filled from a small direct pair sample${guide.runes.sample_n ? ` · ${guide.runes.sample_n} games` : ""}`;
  }
  if (guide.runes.source === "spreadsheet_with_champion_fill") {
    return "Reviewed matchup spreadsheet, with missing icons filled from the champion's common high-rank page";
  }
  if (guide.runes.source === "high_champion_override") {
    return `Common complete high-rank champion page used because the spreadsheet page was incomplete or incompatible${guide.runes.sample_n ? ` · ${guide.runes.sample_n} games` : ""}`;
  }
  return "Reviewed matchup spreadsheet";
}

function PlanEntries({ entries }: { entries: MatchupLaningPlanEntry[] }) {
  return (
    <div className="grid gap-2">
      {entries.map((entry) => (
        <div key={entry.label} className="rounded-md border bg-background/40 p-2.5">
          <p className="text-xs font-medium text-foreground">{entry.label}</p>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">{entry.detail}</p>
        </div>
      ))}
    </div>
  );
}

export function MatchupGuide({
  role,
  championId,
  enemyChampionId,
  emphasis,
}: {
  role: CounterRole;
  championId: number;
  enemyChampionId: number;
  emphasis: CounterBand;
}) {
  const [guide, setGuide] = useState<Guide | null>(null);
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!open || guide || failed) return;
    const controller = new AbortController();
    getMatchupGuide(championId, enemyChampionId, role, controller.signal)
      .then(setGuide)
      .catch(() => setFailed(true));
    return () => controller.abort();
  }, [open, guide, failed, attempt, championId, enemyChampionId, role]);

  const retry = () => {
    setFailed(false);
    setAttempt((value) => value + 1);
  };

  return (
    <section className="rounded-xl border bg-muted/20 p-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h4 className="font-medium">Matchup build and lane plan</h4>
          <p className="text-xs text-muted-foreground">Reviewed guide for this exact lane matchup.</p>
        </div>
        <Button size="xs" variant="outline" onClick={() => setOpen((value) => !value)}>
          {open ? "Hide guide" : "Show guide"}
        </Button>
      </div>

      {open ? (
        <div className="mt-4">
          <ItemTimeline
            role={role}
            championId={championId}
            enemyChampionId={enemyChampionId}
            emphasis={emphasis}
            reviewedItems={guide?.items}
          />
        </div>
      ) : null}
      {open && !guide && !failed ? <p className="mt-3 text-xs text-muted-foreground">Loading guide…</p> : null}
      {open && failed ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <p className="text-xs text-muted-foreground">
            This guide could not be loaded right now. The reviewed matchup may still be available after a retry.
          </p>
          <Button size="xs" variant="outline" onClick={retry}>Retry guide</Button>
        </div>
      ) : null}
      {open && guide ? (
        <div className="mt-4 space-y-5">
          <ComponentPath guide={guide} />

          <div className="flex flex-wrap items-center gap-4 rounded-lg border bg-background/40 p-3">
            <Item item={guide.boots_item} />
            <div className="min-w-48 flex-1 text-xs text-muted-foreground">
              <p className="font-medium text-foreground">Boot priority</p>
              {guide.boots_timing ? (
                <p className="mt-1">
                  Usually completed {guide.boots_timing.priority}, around {guide.boots_timing.median_minute.toFixed(1)} minutes
                  {` (${guide.boots_timing.sample_n} high-rank purchases).`}
                </p>
              ) : (
                <p className="mt-1">Use the matchup recommendation; there is not enough purchase-timeline data for a timing claim.</p>
              )}
            </div>
          </div>

          <div>
            <p className="text-xs font-medium uppercase text-muted-foreground">Rune tree</p>
            {guide.runes.primary ? (
              <div className="mt-2 grid gap-4 rounded-lg border bg-background/40 p-3 sm:grid-cols-2">
                <div>
                  <p className="mb-2 text-xs font-medium text-muted-foreground">Primary · {guide.runes.primary_style?.name ?? "tree"}</p>
                  <RuneRow style={guide.runes.primary_style} runes={[guide.runes.primary, ...guide.runes.primary_runes]} />
                </div>
                <div>
                  <p className="mb-2 text-xs font-medium text-muted-foreground">Secondary · {guide.runes.secondary_style?.name ?? "tree"}</p>
                  <RuneRow style={guide.runes.secondary_style} runes={guide.runes.secondary} />
                </div>
                <p className="text-[11px] text-muted-foreground sm:col-span-2">{sourceLabel(guide)}</p>
              </div>
            ) : (
              <p className="mt-1 text-sm text-muted-foreground">{guide.keystone} · {guide.secondary}</p>
            )}
          </div>

          {guide.anti_heal_item ? (
            <div className="flex items-center gap-3 rounded-lg border border-rose-500/25 bg-rose-500/5 p-2">
              <Item item={guide.anti_heal_item} />
              <p className="text-xs text-muted-foreground"><span className="font-medium text-foreground">Anti-heal:</span> {guide.anti_heal}</p>
            </div>
          ) : null}

          <div>
            <p className="text-xs font-medium uppercase text-muted-foreground">Laning plan</p>
            {guide.laning_plan ? (
              <div className="mt-2 space-y-4">
                <p className="text-sm leading-6">{guide.laning_plan.summary}</p>
                <div className="grid gap-4 lg:grid-cols-2">
                  <div>
                    <p className="mb-2 text-xs font-medium text-muted-foreground">Trade windows</p>
                    <PlanEntries entries={guide.laning_plan.windows} />
                  </div>
                  <div>
                    <p className="mb-2 text-xs font-medium text-muted-foreground">Power spikes</p>
                    <PlanEntries entries={guide.laning_plan.spikes} />
                  </div>
                </div>
                <div className="rounded-md border border-amber-500/25 bg-amber-500/5 p-3">
                  <p className="text-xs font-medium text-foreground">Enemy answer to play around</p>
                  <p className="mt-1 text-sm leading-6 text-muted-foreground">{guide.laning_plan.enemy_answer}</p>
                </div>
                <p className="text-[11px] text-muted-foreground">{guide.laning_plan.source}</p>
              </div>
            ) : (
              <p className="mt-1 text-sm leading-6">{guide.tip}</p>
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
}
