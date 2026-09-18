"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { cn } from "cn";

import { Input } from "@/components/ui/input";
import { ChampionIcon } from "@/components/ChampionIcon";
import { championName, type ChampionNameMap } from "@/lib/champions";

/** Long enough to browse, short enough to keep the DOM small. */
const MAX_VISIBLE = 50;

/**
 * Champion id picker over Data Dragon names: a combobox with a listbox popup,
 * so the whole list is reachable by typing, the arrow keys, or the mouse. The
 * numeric id is shown beside each name because ids are what the API speaks and
 * a name that Data Dragon has not loaded yet still resolves to something real.
 */
export function ChampionPicker({
  options,
  names,
  value,
  onChange,
  disabled = false,
  label = "Enemy champion",
  inputId = "enemy-champion",
}: {
  options: readonly number[];
  names: ChampionNameMap;
  value: number | null;
  onChange: (championId: number | null) => void;
  disabled?: boolean;
  label?: string;
  inputId?: string;
}) {
  const listboxId = `${inputId}-listbox`;
  const optionId = (championId: number) => `${inputId}-option-${championId}`;
  const [query, setQuery] = useState(() =>
    value === null ? "" : championName(names, value)
  );
  const [open, setOpen] = useState(false);
  // The highlighted option belongs to the query it was chosen under. Keeping
  // the two together lets a new query start the highlight at the top of the
  // list while rendering, instead of painting a stale highlight and correcting
  // it from an effect afterwards.
  const [highlight, setHighlight] = useState({ query: "", index: 0 });
  const rootRef = useRef<HTMLDivElement | null>(null);

  const matches = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return options;
    return options.filter((championId) =>
      championName(names, championId).toLowerCase().includes(needle)
    );
  }, [names, options, query]);

  const visible = matches.slice(0, MAX_VISIBLE);
  const activeIndex = highlight.query === query ? highlight.index : 0;
  const active = visible[activeIndex];
  const namesLoaded = options.length > 0;

  function setActiveIndex(index: number) {
    setHighlight({ query, index });
  }

  useEffect(() => {
    if (!open) return;
    function handlePointerDown(event: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handlePointerDown);
    return () => document.removeEventListener("mousedown", handlePointerDown);
  }, [open]);

  function select(championId: number) {
    onChange(championId);
    setQuery(championName(names, championId));
    setOpen(false);
  }

  return (
    <div ref={rootRef} className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <label htmlFor={`${inputId}-input`} className="text-sm font-medium">
          {label}
        </label>
        {value !== null ? (
          <button
            type="button"
            onClick={() => {
              onChange(null);
              setQuery("");
            }}
            className="rounded text-xs text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            Clear selection
          </button>
        ) : null}
      </div>

      {namesLoaded ? (
        <div className="relative">
          <Input
            id={`${inputId}-input`}
            role="combobox"
            aria-expanded={open}
            aria-controls={listboxId}
            aria-autocomplete="list"
            aria-activedescendant={
              open && active !== undefined ? optionId(active) : undefined
            }
            value={query}
            disabled={disabled}
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            placeholder="Type a champion name"
            onChange={(event) => {
              setQuery(event.target.value);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                setOpen(true);
                setActiveIndex(Math.min(visible.length - 1, activeIndex + 1));
              } else if (event.key === "ArrowUp") {
                event.preventDefault();
                setActiveIndex(Math.max(0, activeIndex - 1));
              } else if (event.key === "Enter") {
                if (open && active !== undefined) {
                  event.preventDefault();
                  select(active);
                }
              } else if (event.key === "Escape") {
                setOpen(false);
              }
            }}
          />

          {open ? (
            <ul
              id={listboxId}
              role="listbox"
              aria-label="Champion matches"
              className="absolute z-10 mt-1 max-h-72 w-full overflow-y-auto rounded-lg border bg-popover p-1 text-sm shadow-lg"
            >
              {visible.length === 0 ? (
                <li className="px-2 py-1.5 text-muted-foreground">
                  No champion matches that name.
                </li>
              ) : (
                visible.map((championId, index) => (
                  <li
                    key={championId}
                    id={optionId(championId)}
                    role="option"
                    aria-selected={championId === value}
                    onMouseDown={(event) => event.preventDefault()}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={() => select(championId)}
                    className={cn(
                      "flex cursor-pointer items-center justify-between gap-2 rounded-md px-2 py-1.5",
                      index === activeIndex
                        ? "bg-muted text-foreground"
                        : "text-foreground/90",
                      championId === value ? "font-medium" : undefined
                    )}
                  >
                    <span className="flex items-center gap-2">
                      <ChampionIcon
                        championId={championId}
                        champions={names}
                        size={20}
                      />
                      {championName(names, championId)}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {championId}
                    </span>
                  </li>
                ))
              )}
            </ul>
          ) : null}
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          Riot&apos;s Data Dragon champion list is not available right now, so
          there is nothing to search. The shortcuts below still work.
        </p>
      )}

      {namesLoaded && matches.length > visible.length ? (
        <p className="text-xs text-muted-foreground">
          Showing the first {MAX_VISIBLE} of {matches.length} matches. Type to
          narrow the list.
        </p>
      ) : null}
    </div>
  );
}
