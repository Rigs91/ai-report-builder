"use client";

import Link from "next/link";

type ReferenceDrawerProps = {
  open: boolean;
  onClose: () => void;
  src: string;
  workflowHref: string;
};

export function ReferenceDrawer({ open, onClose, src, workflowHref }: ReferenceDrawerProps) {
  if (!open) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-stone-950/30 backdrop-blur-sm" data-testid="reference-drawer">
      <button type="button" className="flex-1" aria-label="Close reference overlay" onClick={onClose} />
      <div className="flex h-full w-full max-w-[720px] flex-col border-l border-line bg-white shadow-[0_24px_64px_rgba(15,23,42,0.22)]">
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-muted">Guide + Reference</p>
            <p className="text-sm text-foreground">Session-aware workflow notes and definitions</p>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href={workflowHref}
              className="rounded-full border border-line bg-white px-4 py-2 text-sm font-semibold text-foreground transition hover:border-line-strong"
              onClick={onClose}
              data-testid="return-to-workflow-drawer"
            >
              Return to workflow
            </Link>
            <button
              type="button"
              className="rounded-full border border-line bg-white px-4 py-2 text-sm font-semibold text-foreground transition hover:border-line-strong"
              onClick={onClose}
              data-testid="close-reference-drawer"
            >
              Close
            </button>
          </div>
        </div>
        <iframe title="Reference guide" src={src} className="min-h-0 flex-1 border-0 bg-white" />
      </div>
    </div>
  );
}
