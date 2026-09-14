"use client";

import { Info } from "lucide-react";
import { cn } from "cn";

import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

/**
 * Small inline info affordance built on shadcn/ui's tooltip. Used to explain
 * context (for example, why the future laning report is Top/Middle only)
 * without disabling or hiding anything.
 */
export function InfoTooltip({
  label,
  children,
  className,
}: {
  label: string;
  children?: React.ReactNode;
  className?: string;
}) {
  return (
    <Tooltip>
      <TooltipTrigger
        type="button"
        aria-label={label}
        className={cn(
          "inline-flex align-middle text-muted-foreground transition-colors hover:text-foreground",
          className
        )}
      >
        <Info className="size-3.5" />
      </TooltipTrigger>
      <TooltipContent>{children ?? label}</TooltipContent>
    </Tooltip>
  );
}
