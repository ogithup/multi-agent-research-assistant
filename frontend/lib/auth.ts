"use client";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const ACCESS_TOKEN_KEY = "mara_access_token";
const REFRESH_TOKEN_KEY = "mara_refresh_token";
const USER_EMAIL_KEY = "mara_user_email";
const MEMORY_ENABLED_KEY = "mara_memory_enabled";

export interface AuthSession {
  accessToken: string;
  refreshToken?: string;
  email?: string;
}

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(ACCESS_TOKEN_KEY);
}

export function getRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(REFRESH_TOKEN_KEY);
}

export function getUserEmail(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(USER_EMAIL_KEY);
}

export function setAuthSession(session: AuthSession): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(ACCESS_TOKEN_KEY, session.accessToken);
  if (session.refreshToken) {
    window.localStorage.setItem(REFRESH_TOKEN_KEY, session.refreshToken);
  }
  if (session.email) {
    window.localStorage.setItem(USER_EMAIL_KEY, session.email);
  }
}

export function clearAuthSession(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(ACCESS_TOKEN_KEY);
  window.localStorage.removeItem(REFRESH_TOKEN_KEY);
  window.localStorage.removeItem(USER_EMAIL_KEY);
}

export function getMemoryEnabled(): boolean {
  if (typeof window === "undefined") return true;
  const raw = window.localStorage.getItem(MEMORY_ENABLED_KEY);
  if (raw === null) return true;
  return raw === "true";
}

export function setMemoryEnabled(enabled: boolean): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(MEMORY_ENABLED_KEY, String(enabled));
}

export async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return null;

  try {
    const res = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!res.ok) return null;
    const data = (await res.json()) as {
      access_token?: string;
      refresh_token?: string;
    };
    if (!data.access_token) return null;
    setAuthSession({
      accessToken: data.access_token,
      refreshToken: data.refresh_token ?? refreshToken,
      email: getUserEmail() ?? undefined,
    });
    return data.access_token;
  } catch {
    return null;
  }
}

export async function authFetch(
  input: string,
  init: RequestInit = {}
): Promise<Response> {
  const token = getAccessToken();
  const headers = new Headers(init.headers ?? {});
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response = await fetch(input, { ...init, headers });
  if (response.status === 401) {
    const nextToken = await refreshAccessToken();
    if (nextToken) {
      const retryHeaders = new Headers(init.headers ?? {});
      retryHeaders.set("Authorization", `Bearer ${nextToken}`);
      response = await fetch(input, { ...init, headers: retryHeaders });
    }
  }
  return response;
}
