"use client";

import { useSyncExternalStore } from "react";

import { ReportBuilderShell } from "./report-builder-shell";

function LoadingShell() {
  return (
    <main className="min-h-screen">
      <div className="mx-auto flex min-h-screen w-full max-w-[1480px] items-center justify-center px-5 py-6 lg:px-8">
        <div className="w-full max-w-3xl rounded-[28px] border border-line bg-white/85 p-8 shadow-[0_28px_60px_rgba(30,106,100,0.08)]">
          <p className="eyebrow">AI First Report Builder</p>
          <h1 className="section-title mt-2 text-3xl text-foreground">Loading the report-builder workspace</h1>
          <p className="mt-3 max-w-2xl text-sm leading-7 text-muted">
            Restoring the local session and interactive workflow shell.
          </p>
        </div>
      </div>
    </main>
  );
}

export function ReportBuilderShellEntry() {
  const mounted = useSyncExternalStore(
    () => () => undefined,
    () => true,
    () => false,
  );

  if (!mounted) {
    return <LoadingShell />;
  }

  return <ReportBuilderShell />;
}
