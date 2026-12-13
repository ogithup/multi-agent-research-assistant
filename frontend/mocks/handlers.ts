import { http, HttpResponse } from "msw";
import type {
  AskResponse,
  CreateResearchBody,
  CreateResearchResponse,
  ReportListResponse,
  ReportResponse,
  ResearchStatusResponse,
  TraceResponse,
} from "../lib/api/client";

const jobs = new Map<
  string,
  { question: string; status: ResearchStatusResponse["status"]; reportId: string }
>();

const mockReports: ReportListResponse["items"] = [
  {
    id: "rep_demo_1",
    job_id: "job_demo_1",
    title: "EdgeFace ve GhostFaceNet karşılaştırması",
    question: "Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i karşılaştır",
    summary: "Örnek özet (MSW verisi).",
    created_at: "2026-12-03T18:20:00Z",
    depth: "standard",
  },
];

export const handlers = [
  http.get("/api/v1/reports", ({ request }) => {
    const query = new URL(request.url).searchParams.get("query")?.toLowerCase() ?? "";
    const items = mockReports.filter((r) => r.question.toLowerCase().includes(query));
    const response: ReportListResponse = { items, total: items.length, page: 1, page_size: 50 };
    return HttpResponse.json(response);
  }),

  http.delete("/api/v1/reports/:id", ({ params }) => {
    const index = mockReports.findIndex((r) => r.id === String(params.id));
    if (index === -1) {
      return HttpResponse.json({ detail: "Report not found" }, { status: 404 });
    }
    mockReports.splice(index, 1);
    return new HttpResponse(null, { status: 204 });
  }),

  http.post("/api/v1/research", async ({ request }) => {
    const body = (await request.json()) as CreateResearchBody;
    const jobId = `job_${Date.now()}`;
    const reportId = `rep_${jobId}`;

    jobs.set(jobId, {
      question: body.question,
      status: "running",
      reportId,
    });

    const response: CreateResearchResponse = {
      job_id: jobId,
      status: "queued",
    };

    return HttpResponse.json(response, { status: 202 });
  }),

  http.get("/api/v1/research/:id", ({ params }) => {
    const id = String(params.id);
    const existing = jobs.get(id);

    if (!existing) {
      return HttpResponse.json({ detail: "Job not found" }, { status: 404 });
    }

    if (existing.status === "running") {
      existing.status = "completed";
    }

    const response: ResearchStatusResponse = {
      job_id: id,
      status: existing.status,
      report_id: existing.reportId,
      cost_usd: 0.14,
    };

    return HttpResponse.json(response);
  }),

  http.get("/api/v1/reports/:id", ({ params }) => {
    const id = String(params.id);
    const matchedJob = Array.from(jobs.values()).find((j) => j.reportId === id);

    const response: ReportResponse = {
      id,
      question:
        matchedJob?.question ??
        "Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i karşılaştır",
      markdown: [
        "## Özet",
        "Mobil cihazlarda gerçek zamanlı yüz tanıma senaryosunda model seçimi doğruluk, parametre boyutu ve cihaz içi gecikme dengesine dayanır [1].",
        "",
        "## Karşılaştırma Tablosu",
        "| Model | LFW Doğruluk | Parametre | Tahmini Gecikme | Kaynak |",
        "| :--- | :--- | :--- | :--- | :--- |",
        "| EdgeFace | %99.7 | 1.8M | ~8 ms (örnek referans) | [1] |",
        "| GhostFaceNet | %99.8 | 4.0M | ~12 ms (örnek referans) | [2] |",
        "",
        "## Kaynakça",
        "- [1] EdgeFace Referans Kaydı (Demo 1 Örnek Veri)",
        "- [2] GhostFaceNet Referans Kaydı (Demo 1 Örnek Veri)",
      ].join("\n"),
      sources: [
        { n: 1, title: "EdgeFace Referans Kaydı", url: "https://arxiv.org" },
        { n: 2, title: "GhostFaceNet Referans Kaydı", url: "https://github.com" },
      ],
    };

    return HttpResponse.json(response);
  }),

  http.post("/api/v1/reports/:id/ask", async ({ request }) => {
    const { question } = (await request.json()) as { question: string };
    const response: AskResponse = {
      answer_markdown: `"${question}" sorusu için örnek yanıt (MSW verisi) [1].`,
      cost_usd: 0.002,
      sources: [{ n: 1, title: "EdgeFace Referans Kaydı", url: "https://arxiv.org" }],
    };
    return HttpResponse.json(response);
  }),

  http.get("/api/v1/reports/:id/trace", ({ params }) => {
    const steps: [string, number, number, number][] = [
      ["planner", 1800, 1200, 0.004],
      ["searcher", 3200, 2400, 0.006],
      ["reader", 5200, 3500, 0.012],
      ["analyst", 4100, 4200, 0.018],
      ["writer", 6400, 3000, 0.015],
    ];
    const response: TraceResponse = {
      report_id: String(params.id),
      trace_id: null,
      steps: steps.map(([agent, duration_ms, tokens, cost_usd], i) => ({
        agent,
        duration_ms,
        tokens,
        cost_usd,
        started_at: new Date(Date.UTC(2026, 11, 3, 18, 20, i * 7)).toISOString(),
      })),
    };
    return HttpResponse.json(response);
  }),
];
