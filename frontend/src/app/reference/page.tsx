import { Suspense } from "react";

import { ReferenceGuide } from "@/components/reference-guide";

export default function ReferencePage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-background" />}>
      <ReferenceGuide />
    </Suspense>
  );
}
