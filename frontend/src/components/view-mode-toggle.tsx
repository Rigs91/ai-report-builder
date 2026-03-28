"use client";

import type { AppViewMode } from "@/lib/types";

type ViewModeToggleProps = {
  value: AppViewMode;
  onChange: (value: AppViewMode) => void;
};

export function ViewModeToggle({ value, onChange }: ViewModeToggleProps) {
  return (
    <div
      className="isolate inline-grid grid-cols-2 overflow-hidden rounded-full border border-line bg-white/80 p-1 shadow-sm"
      data-testid="view-mode-toggle"
      aria-label="Application view mode"
    >
      <button
        type="button"
        className={`relative min-w-[88px] rounded-full px-4 py-1.5 text-sm font-semibold transition ${
          value === "guided" ? "bg-accent text-white" : "text-stone-600 hover:bg-surface hover:text-foreground"
        }`}
        onClick={() => onChange("guided")}
        data-testid="view-mode-guided"
      >
        Guided
      </button>
      <button
        type="button"
        className={`relative min-w-[88px] rounded-full px-4 py-1.5 text-sm font-semibold transition ${
          value === "classic" ? "bg-accent text-white" : "text-stone-600 hover:bg-surface hover:text-foreground"
        }`}
        onClick={() => onChange("classic")}
        data-testid="view-mode-classic"
      >
        Classic
      </button>
    </div>
  );
}
