import { startMocks } from "@/mocks/browser";
import { authFetch } from "@/lib/auth";
import type { paths } from "./schema";

export type CreateResearchBody = NonNullable<
  paths["/api/v1/research"]["post"]["requestBody"]
>["content"]["application/json"];
export type CreateResearchResponse =
  paths["/api/v1/research"]["post"]["responses"]["202"]["content"]["application/json"];
export type ResearchStatusResponse =
  paths["/api/v1/research/{id}"]["get"]["responses"]["200"]["content"]["application/json"];
export type ReportResponse =
  paths["/api/v1/reports/{id}"]["get"]["responses"]["200"]["content"]["application/json"];
export type AskResponse =
  paths["/api/v1/reports/{id}/ask"]["post"]["responses"]["200"]["content"]["application/json"];
export type TraceResponse =
  paths["/api/v1/reports/{id}/trace"]["get"]["responses"]["200"]["content"]["application/json"];
export type UploadResponse =
  paths["/api/v1/uploads"]["post"]["responses"]["201"]["content"]["application/json"];
export type ReportListResponse =
  paths["/api/v1/reports"]["get"]["responses"]["200"]["content"]["application/json"];
export type ReportListItem = ReportListResponse["items"][number];

export const DEPTH_LABELS: Record<NonNullable<ReportListItem["depth"]>, string> = {
  quick: "Hızlı",
  standard: "Standart",
  deep: "Derin",
};

// compose and .env.example call it NEXT_PUBLIC_API_BASE_URL; accept both names.
const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const USE_MOCKS =
  process.env.NEXT_PUBLIC_ENABLE_MSW !== "false" && process.env.NODE_ENV === "development";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  // A request sent before the mock worker is ready reaches Next.js and returns 404.
  if (USE_MOCKS) {
    await startMocks();
  }

  // A multipart body needs the browser's own Content-Type (with its boundary).
  const isForm = init?.body instanceof FormData;
  // authFetch adds the Bearer token and retries once with a refreshed token on 401.
  const res = await authFetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      ...(isForm ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    throw new Error(`API error (${res.status}): ${res.statusText}`);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

export const apiClient = {
  createResearch(body: CreateResearchBody) {
    return request<CreateResearchResponse>("/api/v1/research", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  getResearch(id: string) {
    return request<ResearchStatusResponse>(`/api/v1/research/${encodeURIComponent(id)}`);
  },
  getReport(id: string) {
    return request<ReportResponse>(`/api/v1/reports/${encodeURIComponent(id)}`);
  },
  askReport(id: string, question: string) {
    return request<AskResponse>(`/api/v1/reports/${encodeURIComponent(id)}/ask`, {
      method: "POST",
      body: JSON.stringify({ question }),
    });
  },
  getReportTrace(id: string) {
    return request<TraceResponse>(`/api/v1/reports/${encodeURIComponent(id)}/trace`);
  },
  uploadPdf(file: File) {
    const body = new FormData();
    body.append("file", file);
    return request<UploadResponse>("/api/v1/uploads", { method: "POST", body });
  },
  listReports(params: { query?: string; page?: number; pageSize?: number } = {}) {
    const search = new URLSearchParams({
      page: String(params.page ?? 1),
      page_size: String(params.pageSize ?? 50),
    });
    if (params.query?.trim()) {
      search.set("query", params.query.trim());
    }
    return request<ReportListResponse>(`/api/v1/reports?${search.toString()}`);
  },
  deleteReport(id: string) {
    return request<void>(`/api/v1/reports/${encodeURIComponent(id)}`, { method: "DELETE" });
  },
};
