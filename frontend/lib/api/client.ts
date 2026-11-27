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

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    throw new Error(`API error (${res.status}): ${res.statusText}`);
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
};
