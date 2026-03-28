"use client";

import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { AppViewMode, IntentBrief, RepairActionDecision, ReportContract, SessionSnapshot } from "./types";

interface ReportStoreState {
  appViewMode: AppViewMode;
  workflowStep: "upload" | "repair" | "contract" | "report";
  sessionId: string | null;
  snapshot: SessionSnapshot | null;
  intentBrief: IntentBrief | null;
  reportContract: ReportContract | null;
  intentPrompt: string;
  repairDecisions: Record<string, RepairActionDecision>;
  error: string | null;
  setAppViewMode: (appViewMode: AppViewMode) => void;
  setWorkflowStep: (workflowStep: "upload" | "repair" | "contract" | "report") => void;
  setSessionId: (sessionId: string | null) => void;
  setSnapshot: (snapshot: SessionSnapshot | null) => void;
  setIntentBrief: (intentBrief: IntentBrief | null) => void;
  setReportContract: (reportContract: ReportContract | null) => void;
  setIntentPrompt: (intentPrompt: string) => void;
  setRepairDecisions: (
    repairDecisions:
      | Record<string, RepairActionDecision>
      | ((current: Record<string, RepairActionDecision>) => Record<string, RepairActionDecision>),
  ) => void;
  setError: (error: string | null) => void;
  resetForNewUpload: () => void;
  reset: () => void;
}

export const useReportStore = create<ReportStoreState>()(
  persist(
    (set) => ({
      appViewMode: "guided",
      workflowStep: "upload",
      sessionId: null,
      snapshot: null,
      intentBrief: null,
      reportContract: null,
      intentPrompt: "",
      repairDecisions: {},
      error: null,
      setAppViewMode: (appViewMode) => set({ appViewMode }),
      setWorkflowStep: (workflowStep) =>
        set((state) => (state.workflowStep === workflowStep ? state : { workflowStep })),
      setSessionId: (sessionId) => set({ sessionId }),
      setSnapshot: (snapshot) => set({ snapshot }),
      setIntentBrief: (intentBrief) => set({ intentBrief }),
      setReportContract: (reportContract) => set({ reportContract }),
      setIntentPrompt: (intentPrompt) => set({ intentPrompt }),
      setRepairDecisions: (repairDecisions) =>
        set((state) => ({
          repairDecisions:
            typeof repairDecisions === "function" ? repairDecisions(state.repairDecisions) : repairDecisions,
        })),
      setError: (error) => set({ error }),
      resetForNewUpload: () =>
        set({
          workflowStep: "upload",
          snapshot: null,
          intentBrief: null,
          reportContract: null,
          intentPrompt: "",
          repairDecisions: {},
          error: null,
        }),
      reset: () =>
        set({
          workflowStep: "upload",
          sessionId: null,
          snapshot: null,
          intentBrief: null,
          reportContract: null,
          intentPrompt: "",
          repairDecisions: {},
          error: null,
        }),
    }),
    {
      name: "ai-first-report-builder-session",
      skipHydration: true,
      partialize: (state) => ({
        appViewMode: state.appViewMode,
        workflowStep: state.workflowStep,
        sessionId: state.sessionId,
        intentPrompt: state.intentPrompt,
        intentBrief: state.intentBrief,
        reportContract: state.reportContract,
        repairDecisions: state.repairDecisions,
      }),
    },
  ),
);
