import { LiveResearchClient } from "@/components/research/LiveResearchClient";

export default async function ResearchDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <LiveResearchClient jobId={id} />;
}
