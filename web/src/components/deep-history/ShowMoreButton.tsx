"use client";

import { Button } from "@/components/ui/button";

/**
 * Toggle under a list that was cut short. Renders nothing when everything
 * already fits, so short histories never show a pointless button.
 */
export function ShowMoreButton({
  expanded,
  total,
  limit,
  noun,
  onToggle,
}: {
  expanded: boolean;
  total: number;
  limit: number;
  /** Plural noun for the label, e.g. "champions". */
  noun: string;
  onToggle: () => void;
}) {
  if (total <= limit) return null;
  return (
    <div className="border-t border-border px-3 py-2 text-center">
      <Button
        type="button"
        size="sm"
        variant="outline"
        aria-expanded={expanded}
        onClick={onToggle}
      >
        {expanded ? `Show fewer ${noun}` : `Show all ${total} ${noun}`}
      </Button>
    </div>
  );
}
