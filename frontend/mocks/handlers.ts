import { http, HttpResponse } from "msw";
import type {
  CreateResearchBody,
  CreateResearchResponse,
  ReportResponse,
  ResearchStatusResponse,
} from "../lib/api/client";

const jobs = new Map<
  string,
  { question: string; status: ResearchStatusResponse["status"]; reportId: string }
>();

export const handlers = [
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
];
