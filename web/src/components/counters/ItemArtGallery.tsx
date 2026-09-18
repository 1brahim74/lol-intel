"use client";

import { useEffect, useState } from "react";

import { getGuideItems, type MatchupGuideItem } from "@/lib/api";

export function ItemArtGallery() {
  const [items, setItems] = useState<MatchupGuideItem[] | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getGuideItems(controller.signal).then((response) => setItems(response.items)).catch(() => setItems([]));
    return () => controller.abort();
  }, []);

  return (
    <section className="rounded-xl border bg-muted/20 p-4" aria-labelledby="item-art-test-heading">
      <h2 id="item-art-test-heading" className="font-semibold">Item artwork test</h2>
      <p className="mt-1 text-sm text-muted-foreground">Every item used by a matchup guide. Please flag any icon that does not match its label.</p>
      {items === null ? <p className="mt-3 text-sm text-muted-foreground">Loading item artwork…</p> : (
        <div className="mt-4 grid grid-cols-4 gap-3 sm:grid-cols-6 md:grid-cols-8">
          {items.map((item) => <div key={`${item.id}-${item.name}`} className="flex min-w-0 flex-col items-center gap-1 text-center text-[10px] text-muted-foreground">
            {item.id ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img className="h-10 w-10 rounded-md ring-1 ring-foreground/15" src={`/item-art/${item.id}.png`} alt={item.name} onError={(event) => { event.currentTarget.onerror = null; event.currentTarget.src = "/item-art/missing.svg"; }} />
            ) : null}
            <span className="w-full truncate" title={item.name}>{item.name}</span>
          </div>)}
        </div>
      )}
    </section>
  );
}
