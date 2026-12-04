import { Suspense } from "react";
import { LiveResearchClient } from "@/components/research/LiveResearchClient";

async function ResearchDetailContent({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <LiveResearchClient jobId={id} />;
}

export default function ResearchDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  return (
    <Suspense
      fallback={
        <div className="space-y-4 p-6 text-sm text-muted-foreground">
          Canlı araştırma yükleniyor...
        </div>
      }
    >
      <ResearchDetailContent params={params} />
    </Suspense>
  );
}
