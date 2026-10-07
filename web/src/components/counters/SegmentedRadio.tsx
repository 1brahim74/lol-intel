"use client";

import { Check } from "lucide-react";
import { cn } from "cn";

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
  hint?: string;
}

/**
 * A small radio group used for both the role toggle and the skill ladder.
 *
 * It is a real radiogroup rather than a row of toggle buttons: radios carry
 * "exactly one of these is the current choice" to a screen reader, arrow keys
 * move between the options, and the selected option is marked with a check
 * glyph as well as colour, because colour alone is not a label.
 */
export function SegmentedRadio<T extends string>({
  legend,
  helpId,
  options,
  value,
  onChange,
  disabled = false,
  className,
}: {
  legend: string;
  helpId?: string;
  options: readonly SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  disabled?: boolean;
  className?: string;
}) {
  function move(delta: number) {
    const index = options.findIndex((option) => option.value === value);
    if (index < 0) return;
    const next = Math.min(options.length - 1, Math.max(0, index + delta));
    const option = options[next];
    if (option && option.value !== value) onChange(option.value);
  }

  return (
    <div
      role="radiogroup"
      aria-label={legend}
      aria-describedby={helpId}
      className={cn("flex flex-wrap gap-2", className)}
      onKeyDown={(event) => {
        if (event.key === "ArrowRight" || event.key === "ArrowDown") {
          event.preventDefault();
          move(1);
        } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
          event.preventDefault();
          move(-1);
        }
      }}
    >
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            disabled={disabled}
            onClick={() => onChange(option.value)}
            className={cn(
              "flex min-w-36 flex-1 flex-col items-start gap-0.5 rounded-lg border px-3 py-2 text-left text-sm transition-colors outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 motion-reduce:transition-none",
              selected
                ? "border-transparent bg-primary text-primary-foreground"
                : "border-border bg-background text-muted-foreground hover:bg-muted hover:text-foreground"
            )}
          >
            <span className="flex items-center gap-1.5 font-medium">
              {selected ? <Check aria-hidden="true" className="size-3.5" /> : null}
              {option.label}
            </span>
            {option.hint ? (
              <span
                className={cn(
                  "text-xs",
                  selected ? "text-primary-foreground/80" : "text-muted-foreground"
                )}
              >
                {option.hint}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
