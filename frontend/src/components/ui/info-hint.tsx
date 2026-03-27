"use client";

import { useState } from "react";
import { Info } from "lucide-react";

interface InfoHintProps {
  label: string;
  detail: string;
}

export function InfoHint({ label, detail }: InfoHintProps) {
  const [open, setOpen] = useState(false);

  return (
    <span
      className="relative inline-flex items-center"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        aria-label={`More information about ${label}`}
        aria-expanded={open}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={() => setOpen((current) => !current)}
        className="inline-flex h-6 w-6 items-center justify-center rounded-full border border-line bg-white/75 text-muted transition hover:border-line-strong hover:text-foreground focus:outline-none focus:ring-2 focus:ring-accent/20"
      >
        <Info className="h-3.5 w-3.5" />
      </button>
      {open ? (
        <span className="absolute left-1/2 top-[calc(100%+0.65rem)] z-20 w-64 -translate-x-1/2 rounded-[18px] border border-line bg-surface-strong px-3 py-2 text-left text-xs leading-6 text-muted shadow-[0_18px_36px_rgba(37,48,48,0.12)]">
          <span className="font-semibold text-foreground">{label}</span>
          <span className="mt-1 block">{detail}</span>
        </span>
      ) : null}
    </span>
  );
}
