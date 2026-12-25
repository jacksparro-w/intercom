import React from "react";
import { cn } from "@/lib/utils";

export function SagittariuzLogo({
  collapsed = false,
  lightText = false,
  className,
}: {
  collapsed?: boolean;
  lightText?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("inline-flex items-center gap-2.5 select-none", className)}>
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand text-white shadow-sm">
        <svg
          viewBox="0 0 28 28"
          fill="none"
          className="h-5 w-5"
          aria-hidden="true"
        >
          <path
            d="M6 22L21 7M21 7H11.5M21 7V16.5"
            stroke="currentColor"
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="7.5" cy="12" r="2" fill="currentColor" />
          <circle cx="16" cy="20.5" r="2" fill="currentColor" />
        </svg>
      </div>
      {!collapsed ? (
        <div className="leading-tight">
          <div
            className={cn(
              "text-sm font-bold tracking-tight",
              lightText ? "text-slate-100" : "text-ink"
            )}
          >
            Sagittariuz
          </div>
          <div
            className={cn(
              "text-[11px] font-medium",
              lightText ? "text-slate-400" : "text-muted"
            )}
          >
            Connect Enterprise
          </div>
        </div>
      ) : null}
    </div>
  );
}
