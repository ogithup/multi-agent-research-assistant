/**
 * Sahte MARA API'si (mocked mod). Frontend'in API'ye attığı her isteği Playwright yakalar ve
 * docs/api/openapi.json'daki şemalara uyan cevaplar döner. Ağ yok, Docker yok, anahtar yok.
 *
 * Senaryo (`MockScenario`) testin başında verilir; `requests` her isteği kaydeder, böylece test
 * hem ekranı hem de API'ye ne gönderildiğini doğrular.
 */
import type { BrowserContext, Request, Route } from "@playwright/test";
import { MOCK_API_ORIGIN } from "./env";

export type JobOutcome = "completed" | "failed" | "hang";

export interface MockScenario {
  /** SSE akışının sonu: completed (rapor hazır), failed (iş hata verdi), hang (bitmiyor; iptal testi). */
  outcome: JobOutcome;
  /** POST /research durum kodu (202 normal). */
  createStatus: number;
  /** POST /auth/login ve /auth/register durum kodu (200/201 normal, 401 yanlış şifre, 501 henüz yok). */
  authStatus: number;
  /** GET /reports/{id}/export durum kodu (200 normal, 501 henüz yok). */
  exportStatus: number;
  /** POST /reports/{id}/ask durum kodu. */
  askStatus: number;
}

export interface RecordedRequest {
  method: string;
  path: string;
  query: Record<string, string>;
  body: unknown;
  authorization: string | null;
}

export const IDS = {
  job: "6f1c2a9e-1b2c-4d3e-8f90-0a1b2c3d4e5f",
  report: "9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d",
} as const;

export const TOKENS = {
  access: "e2e-access-token",
  refresh: "e2e-refresh-token",
} as const;

export const SOURCES = [
  {
    n: 1,
    id: "11111111-1111-4111-8111-111111111111",
    title: "EdgeFace: Efficient Face Recognition Model for Edge Devices",
    url: "https://arxiv.org/abs/2307.01838",
    type: "arxiv",
    doi: null,
  },
  {
    n: 2,
    id: "22222222-2222-4222-8222-222222222222",
    title: "GhostFaceNets: Lightweight Face Recognition Model from Cheap Operations",
    url: "https://ieeexplore.ieee.org/document/10098610",
    type: "web",
    doi: "10.1109/ACCESS.2023.3266068",
  },
] as const;

export const QUESTION =
  "Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i doğruluk, boyut ve gecikme açısından karşılaştır.";

export const REPORT_MARKDOWN = [
  "## Özet",
  "",
  "EdgeFace yaklaşık 1,8 milyon parametreyle uç cihazlarda düşük gecikme sunar [1]. GhostFaceNet ucuz işlemlerle benzer doğruluğa ulaşır [2].",
  "",
  "## Karşılaştırma",
  "",
  "| Model | Parametre | Not |",
  "|---|---|---|",
  "| EdgeFace | 1,77 M | LFW %99,73 [1] |",
  "| GhostFaceNet | 4,1 M | MegaFace'te güçlü [2] |",
  "",
  "## Sınırlılıklar",
  "",
  "Gecikme ölçümleri farklı donanımlarda yapılmıştır.",
].join("\n");

const SUB_QUESTIONS = [
  { id: "q1", question: "EdgeFace ve GhostFaceNet'in doğrulukları nedir?", queries: ["edgeface accuracy"] },
  { id: "q2", question: "Model boyutları ve gecikmeleri nasıl?", queries: ["ghostfacenet latency"] },
];

const DEFAULT_SCENARIO: MockScenario = {
  outcome: "completed",
  createStatus: 202,
  authStatus: 200,
  exportStatus: 200,
  askStatus: 200,
};

interface SseEvent {
  type: string;
  data: Record<string, unknown>;
}

function ts(offsetSec: number): string {
  return new Date(Date.UTC(2026, 11, 18, 9, 0, offsetSec)).toISOString();
}

/** Backend'in worker'dan yayınladığı sırayla olaylar (app/api/v1/events.py biçimi). */
export function buildEvents(outcome: JobOutcome): SseEvent[] {
  const events: SseEvent[] = [
    { type: "agent_started", data: { agent: "planner", sub_question_id: null, ts: ts(0) } },
    {
      type: "agent_finished",
      data: {
        agent: "planner",
        duration_ms: 1200,
        tokens: 840,
        cost_usd: 0.004,
        sub_questions: SUB_QUESTIONS,
        ts: ts(1),
      },
    },
  ];
  if (outcome === "hang") return events;

  events.push(
    { type: "agent_started", data: { agent: "searcher", sub_question_id: "q1", ts: ts(2) } },
    ...SOURCES.map((s, i) => ({
      type: "source_found",
      data: { source_id: s.id, title: s.title, url: s.url, ts: ts(3 + i) },
    })),
    {
      type: "agent_finished",
      data: { agent: "searcher", duration_ms: 2100, tokens: 1450, cost_usd: 0.006, ts: ts(6) },
    },
  );

  if (outcome === "failed") {
    events.push({
      type: "failed",
      data: { error: { code: "budget_exceeded", message: "İş bütçesi aşıldı" }, ts: ts(7) },
    });
    return events;
  }

  events.push(
    { type: "agent_started", data: { agent: "writer", sub_question_id: null, ts: ts(7) } },
    { type: "report_delta", data: { markdown: REPORT_MARKDOWN.slice(0, 120), ts: ts(8) } },
    { type: "report_delta", data: { markdown: REPORT_MARKDOWN.slice(120), ts: ts(9) } },
    {
      type: "agent_finished",
      data: { agent: "writer", duration_ms: 3300, tokens: 2600, cost_usd: 0.012, ts: ts(10) },
    },
    { type: "completed", data: { report_id: IDS.report, total_cost_usd: 0.022, ts: ts(11) } },
  );
  return events;
}

function sseBody(events: SseEvent[], afterId: number): string {
  // retry: EventSource'un kendi yeniden bağlanma süresi; biten akışı hemen tekrar istemesin.
  let out = "retry: 30000\n\n";
  events.forEach((ev, i) => {
    const id = i + 1;
    if (id <= afterId) return;
    out += `id: ${id}\nevent: ${ev.type}\ndata: ${JSON.stringify(ev.data)}\n\n`;
  });
  return out;
}

export class MockApi {
  readonly requests: RecordedRequest[] = [];
  readonly unhandled: string[] = [];
  scenario: MockScenario;

  constructor(scenario: Partial<MockScenario> = {}) {
    this.scenario = { ...DEFAULT_SCENARIO, ...scenario };
  }

  set(scenario: Partial<MockScenario>): void {
    this.scenario = { ...this.scenario, ...scenario };
  }

  /** Bu yola gelen istekler (örn. "POST /api/v1/research"). */
  calls(methodAndPath: string): RecordedRequest[] {
    const [method, path] = methodAndPath.split(" ");
    return this.requests.filter((r) => r.method === method && r.path === path);
  }

  async install(context: BrowserContext): Promise<void> {
    await context.route(`${MOCK_API_ORIGIN}/**`, (route, request) => this.handle(route, request));
  }

  private cors(request: Request): Record<string, string> {
    return {
      "access-control-allow-origin": request.headers()["origin"] ?? "*",
      "access-control-allow-credentials": "true",
      "access-control-expose-headers": "x-request-id, content-disposition",
    };
  }

  private async json(route: Route, request: Request, status: number, body: unknown): Promise<void> {
    await route.fulfill({
      status,
      headers: { ...this.cors(request), "content-type": "application/json" },
      body: status === 204 ? "" : JSON.stringify(body),
    });
  }

  private error(code: string, message: string) {
    return { error: { code, message, request_id: "e2e" } };
  }

  private async handle(route: Route, request: Request): Promise<void> {
    const url = new URL(request.url());
    const method = request.method();

    if (method === "OPTIONS") {
      await route.fulfill({
        status: 204,
        headers: {
          ...this.cors(request),
          "access-control-allow-methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
          "access-control-allow-headers":
            request.headers()["access-control-request-headers"] ?? "content-type, authorization",
          "access-control-max-age": "600",
        },
      });
      return;
    }

    let body: unknown = null;
    const raw = request.postData();
    if (raw) {
      try {
        body = JSON.parse(raw);
      } catch {
        body = raw.length > 200 ? `${raw.slice(0, 200)}…` : raw;
      }
    }
    this.requests.push({
      method,
      path: url.pathname,
      query: Object.fromEntries(url.searchParams.entries()),
      body,
      authorization: request.headers()["authorization"] ?? null,
    });

    const p = url.pathname;
    const s = this.scenario;
    const key = `${method} ${p}`;

    // ---- system ----
    if (key === "GET /api/v1/health") {
      return this.json(route, request, 200, {
        status: "ok",
        version: "e2e",
        env: "test",
        checks: { database: "ok" },
      });
    }

    // ---- auth (FR-18) ----
    if (key === "POST /api/v1/auth/login" || key === "POST /api/v1/auth/register") {
      if (s.authStatus === 401) {
        return this.json(route, request, 401, this.error("invalid_credentials", "E-posta veya şifre hatalı"));
      }
      if (s.authStatus >= 400) {
        return this.json(route, request, s.authStatus, this.error("not_implemented", "Ships in S4-MU-1"));
      }
      return this.json(route, request, p.endsWith("register") ? 201 : 200, {
        access_token: TOKENS.access,
        refresh_token: TOKENS.refresh,
        token_type: "bearer",
        expires_in: 900,
      });
    }
    if (key === "POST /api/v1/auth/refresh") {
      return this.json(route, request, 200, {
        access_token: `${TOKENS.access}-2`,
        refresh_token: TOKENS.refresh,
        token_type: "bearer",
        expires_in: 900,
      });
    }

    // ---- research (FR-01..FR-03, FR-16) ----
    if (key === "POST /api/v1/research") {
      if (s.createStatus !== 202) {
        return this.json(route, request, s.createStatus, this.error("server_error", "Kuyruğa eklenemedi"));
      }
      return this.json(route, request, 202, {
        job_id: IDS.job,
        status: "queued",
        created_at: ts(0),
        status_url: `/api/v1/research/${IDS.job}`,
        events_url: `/api/v1/research/${IDS.job}/events`,
      });
    }
    if (key === `GET /api/v1/research/${IDS.job}/events`) {
      const afterId = Number(url.searchParams.get("last_event_id") ?? request.headers()["last-event-id"] ?? 0);
      await route.fulfill({
        status: 200,
        headers: {
          ...this.cors(request),
          "content-type": "text/event-stream; charset=utf-8",
          "cache-control": "no-cache",
        },
        body: sseBody(buildEvents(s.outcome), Number.isFinite(afterId) ? afterId : 0),
      });
      return;
    }
    if (key === `GET /api/v1/research/${IDS.job}`) {
      return this.json(route, request, 200, {
        job_id: IDS.job,
        status: s.outcome === "completed" ? "completed" : s.outcome === "failed" ? "failed" : "running",
        question: QUESTION,
        report_id: s.outcome === "completed" ? IDS.report : null,
        cost_usd: 0.022,
      });
    }
    if (key === `POST /api/v1/research/${IDS.job}/cancel`) {
      return this.json(route, request, 202, { job_id: IDS.job, status: "cancelled" });
    }

    // ---- reports (FR-12..FR-17, FR-20) ----
    if (key === "GET /api/v1/reports") {
      const done = this.calls("POST /api/v1/research").length > 0 && s.outcome === "completed";
      const items = done
        ? [
            {
              id: IDS.report,
              job_id: IDS.job,
              title: "EdgeFace ve GhostFaceNet karşılaştırması",
              question: QUESTION,
              summary: "EdgeFace daha küçük, GhostFaceNet benzer doğrulukta.",
              depth: "standard",
              created_at: ts(11),
            },
          ]
        : [];
      return this.json(route, request, 200, {
        items,
        total: items.length,
        page: Number(url.searchParams.get("page") ?? 1),
        page_size: Number(url.searchParams.get("page_size") ?? 20),
      });
    }
    if (key === `GET /api/v1/reports/${IDS.report}`) {
      return this.json(route, request, 200, {
        id: IDS.report,
        job_id: IDS.job,
        title: "EdgeFace ve GhostFaceNet karşılaştırması",
        question: QUESTION,
        summary: "EdgeFace daha küçük, GhostFaceNet benzer doğrulukta.",
        markdown: REPORT_MARKDOWN,
        sources: SOURCES,
        inaccessible_sources: [],
        partial: false,
        created_at: ts(11),
      });
    }
    if (key === `GET /api/v1/reports/${IDS.report}/trace`) {
      return this.json(route, request, 200, {
        report_id: IDS.report,
        trace_id: "trace-e2e",
        steps: [
          { agent: "planner", started_at: ts(0), duration_ms: 1200, tokens: 840, cost_usd: 0.004, output_preview: "2 alt soru" },
          { agent: "searcher", started_at: ts(2), duration_ms: 2100, tokens: 1450, cost_usd: 0.006, output_preview: "2 kaynak" },
          { agent: "writer", started_at: ts(7), duration_ms: 3300, tokens: 2600, cost_usd: 0.012, output_preview: "Rapor" },
        ],
      });
    }
    if (key === `POST /api/v1/reports/${IDS.report}/ask`) {
      if (s.askStatus !== 200) {
        return this.json(route, request, s.askStatus, this.error("server_error", "Yanıtlanamadı"));
      }
      return this.json(route, request, 200, {
        answer_markdown: "EdgeFace, daha az parametresi sayesinde daha düşük gecikme sunar [1].",
        sources: [SOURCES[0]],
        cost_usd: 0.002,
      });
    }
    if (key === `GET /api/v1/reports/${IDS.report}/export`) {
      const format = url.searchParams.get("format") ?? "md";
      if (s.exportStatus !== 200) {
        return this.json(route, request, s.exportStatus, this.error("not_implemented", "Ships in S4-MU-2"));
      }
      const isPdf = format === "pdf";
      await route.fulfill({
        status: 200,
        headers: {
          ...this.cors(request),
          "content-type": isPdf ? "application/pdf" : "text/markdown; charset=utf-8",
          "content-disposition": `attachment; filename="report.${isPdf ? "pdf" : "md"}"`,
        },
        // %PDF başlığı yeter: test içeriğin türünü kontrol eder, PDF'i açmaz.
        body: isPdf ? Buffer.from("%PDF-1.7\n% MARA e2e\n%%EOF\n") : `# ${QUESTION}\n\n${REPORT_MARKDOWN}\n`,
      });
      return;
    }

    // Bilinmeyen uç: testi kırmaz, ama listelenir (yeni bir istek eklendiyse mock güncellenmeli).
    this.unhandled.push(key);
    return this.json(route, request, 404, this.error("not_found", `e2e mock: ${key}`));
  }
}
