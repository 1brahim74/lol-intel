"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { getMatchupGuide, type CounterRole, type MatchupGuide as Guide } from "@/lib/api";

function hdItemArt(name: string) {
  return `https://wiki.leagueoflegends.com/en-us/Special:Redirect/file/${encodeURIComponent(name.replaceAll(" ", "_"))}_item_HD.png?width=64`;
}

function Item({ item }: { item: { name: string; id: number | null } }) {
  return (
    <div className="flex min-w-18 flex-col items-center gap-1 text-center text-[11px] text-muted-foreground">
      {item.id ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          className="h-10 w-10 rounded-md ring-1 ring-foreground/15"
          src={hdItemArt(item.name)}
          alt={item.name}
          onError={(event) => {
            event.currentTarget.onerror = null;
            event.currentTarget.src = `https://ddragon.leagueoflegends.com/cdn/16.18.1/img/item/${item.id}.png`;
          }}
        />
      ) : <div className="flex h-10 w-10 items-center justify-center rounded-md bg-muted text-lg">?</div>}
      <span>{item.name}</span>
    </div>
  );
}

export function MatchupGuide({ role, championId, enemyChampionId }: { role: CounterRole; championId: number; enemyChampionId: number }) {
  const [guide, setGuide] = useState<Guide | null>(null);
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!open || guide || failed) return;
    const controller = new AbortController();
    getMatchupGuide(championId, enemyChampionId, role, controller.signal).then(setGuide).catch(() => setFailed(true));
    return () => controller.abort();
  }, [open, guide, failed, championId, enemyChampionId, role]);
  return <section className="rounded-xl border bg-muted/20 p-3">
    <div className="flex items-center justify-between gap-3"><div><h4 className="font-medium">Matchup build and lane plan</h4><p className="text-xs text-muted-foreground">Reviewed guide for this exact lane matchup.</p></div><Button size="xs" variant="outline" onClick={() => setOpen(!open)}>{open ? "Hide guide" : "Show guide"}</Button></div>
    {open && !guide && !failed ? <p className="mt-3 text-xs text-muted-foreground">Loading guide…</p> : null}
    {open && failed ? <p className="mt-3 text-xs text-muted-foreground">This matchup guide is not available yet.</p> : null}
    {guide ? <div className="mt-4 space-y-4"><div><p className="text-xs font-medium uppercase text-muted-foreground">Core build</p><div className="mt-2 flex flex-wrap gap-3">{guide.items.map((item) => <Item key={item.name} item={item} />)}</div></div><div className="grid gap-3 text-sm sm:grid-cols-2"><p><span className="font-medium">Runes:</span> {guide.keystone} · {guide.secondary}</p><p><span className="font-medium">Boots:</span> {guide.boots}</p></div>{guide.anti_heal_item ? <div className="flex items-center gap-3 rounded-lg border border-rose-500/25 bg-rose-500/5 p-2"><Item item={guide.anti_heal_item} /><p className="text-xs text-muted-foreground"><span className="font-medium text-foreground">Anti-heal:</span> {guide.anti_heal}</p></div> : null}<div><p className="text-xs font-medium uppercase text-muted-foreground">Laning plan</p><p className="mt-1 text-sm leading-6">{guide.tip}</p></div></div> : null}
  </section>;
}
