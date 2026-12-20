"use client";

import { useEffect, useRef, useState } from "react";
import { getAccessToken } from "@/lib/auth";

export type ResearchEventType =
  | "agent_started"
  | "source_found"
  | "agent_finished"
  | "critique"
  | "report_delta"
  | "completed"
  | "failed"
  | "cancelled";

export interface ResearchStreamEvent {
  id: string;
  type: ResearchEventType;
  payload: Record<string, unknown>;
  ts: string;
}

export interface UseResearchEventsOptions {
  enabled?: boolean;
  lastEventId?: string | null;
  useMockStream?: boolean;
}

export interface UseResearchEventsResult {
  events: ResearchStreamEvent[];
  lastEventId: string | null;
  status: "idle" | "connecting" | "open" | "reconnecting" | "closed" | "error";
  error: string | null;
}

const KNOWN_EVENT_TYPES: ResearchEventType[] = [
  "agent_started",
  "source_found",
  "agent_finished",
  "critique",
  "report_delta",
  "completed",
  "failed",
  "cancelled",
];

function getStorageKey(jobId: string): string {
  return `sse_last_event_id:${jobId}`;
}

function readStoredLastEventId(jobId: string, explicit?: string | null): string | null {
  if (explicit) return explicit;
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(getStorageKey(jobId));
  } catch {
    return null;
  }
}

function writeStoredLastEventId(jobId: string, id: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(getStorageKey(jobId), id);
  } catch {
    // Depolama erisimi kisitliysa sessizce gec
  }
}

function getApiBaseUrl(): string {
  // Same variable as lib/api/client.ts; the older name stays as a fallback.
  const base = process.env.NEXT_PUBLIC_API_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
  return base.replace(/\/$/, "");
}

function shouldUseMock(explicit?: boolean): boolean {
  if (typeof explicit === "boolean") return explicit;
  return process.env.NEXT_PUBLIC_ENABLE_MSW === "true";
}

function buildMockEvents(jobId: string): ResearchStreamEvent[] {
  const now = () => new Date().toISOString();
  return [
    {
      id: "1",
      type: "agent_started",
      payload: { agent: "planner", sub_question_id: "q1", job_id: jobId },
      ts: now(),
    },
    {
      id: "2",
      type: "agent_finished",
      payload: { agent: "planner", duration_ms: 1200, tokens: 840, cost_usd: 0.01 },
      ts: now(),
    },
    {
      id: "3",
      type: "agent_started",
      payload: { agent: "searcher", sub_question_id: "q1", job_id: jobId },
      ts: now(),
    },
    {
      id: "4",
      type: "source_found",
      payload: {
        source_id: "s1",
        title: "EdgeFace: Achieving Fast and Accurate Mobile Face Recognition",
        url: "https://arxiv.org/abs/2307.01916",
      },
      ts: now(),
    },
    {
      id: "5",
      type: "agent_finished",
      payload: { agent: "searcher", duration_ms: 2100, tokens: 1450, cost_usd: 0.02 },
      ts: now(),
    },
    {
      id: "6",
      type: "report_delta",
      payload: { markdown: "## Bulgular\nEdgeFace hafif parametre yapısıyla düşük gecikme sunar [1]." },
      ts: now(),
    },
    {
      id: "7",
      type: "completed",
      payload: { job_id: jobId, total_cost_usd: 0.03 },
      ts: now(),
    },
  ];
}

export function useResearchEvents(
  jobId: string | null | undefined,
  options: UseResearchEventsOptions = {}
): UseResearchEventsResult {
  const { enabled = true, lastEventId: initialLastEventId = null, useMockStream } = options;

  const [events, setEvents] = useState<ResearchStreamEvent[]>([]);
  const [lastEventId, setLastEventId] = useState<string | null>(initialLastEventId);
  const [rawStatus, setRawStatus] = useState<
    "idle" | "connecting" | "open" | "reconnecting" | "closed" | "error"
  >("idle");
  const [error, setError] = useState<string | null>(null);

  const lastEventIdRef = useRef<string | null>(initialLastEventId);
  useEffect(() => {
    lastEventIdRef.current = lastEventId;
  }, [lastEventId]);

  useEffect(() => {
    if (!jobId || !enabled) {
      return;
    }

    const startingId = readStoredLastEventId(jobId, initialLastEventId);
    lastEventIdRef.current = startingId;

    const recordEventId = (id: string) => {
      lastEventIdRef.current = id;
      setLastEventId(id);
      writeStoredLastEventId(jobId, id);
    };

    if (shouldUseMock(useMockStream)) {
      const mockList = buildMockEvents(jobId).filter((ev) => {
        if (!lastEventIdRef.current) return true;
        return Number(ev.id) > Number(lastEventIdRef.current);
      });

      const timers: ReturnType<typeof setTimeout>[] = [];
      timers.push(
        setTimeout(() => {
          setLastEventId(startingId);
          setEvents([]);
          setError(null);
          setRawStatus(mockList.length === 0 ? "closed" : "open");
        }, 0)
      );

      mockList.forEach((ev, index) => {
        const timer = setTimeout(() => {
          setEvents((prev) => [...prev, ev]);
          recordEventId(ev.id);
          if (ev.type === "completed" || ev.type === "failed" || ev.type === "cancelled") {
            setRawStatus("closed");
          }
        }, (index + 1) * 450);
        timers.push(timer);
      });

      return () => {
        timers.forEach((t) => clearTimeout(t));
      };
    }

    let isClosedByCleanup = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let reconnectAttempts = 0;
    let eventSource: EventSource | null = null;

    const connect = () => {
      if (isClosedByCleanup) return;
      setRawStatus(reconnectAttempts > 0 ? "reconnecting" : "connecting");

      const baseUrl = getApiBaseUrl();
      const params = new URLSearchParams();
      if (lastEventIdRef.current) {
        params.set("last_event_id", lastEventIdRef.current);
      }
      // EventSource cannot send an Authorization header; the API also reads ?access_token=.
      const accessToken = getAccessToken();
      if (accessToken) {
        params.set("access_token", accessToken);
      }
      const queryStr = params.toString() ? `?${params.toString()}` : "";
      const url = `${baseUrl}/api/v1/research/${encodeURIComponent(jobId)}/events${queryStr}`;

      const es = new EventSource(url);
      eventSource = es;

      es.onopen = () => {
        if (isClosedByCleanup) return;
        reconnectAttempts = 0;
        setError(null);
        setRawStatus("open");
      };

      const handleNamedEvent = (eventType: ResearchEventType) => (rawEvent: MessageEvent) => {
        if (isClosedByCleanup) return;
        const id = rawEvent.lastEventId || String(Date.now());
        recordEventId(id);

        let parsedPayload: Record<string, unknown> = {};
        try {
          parsedPayload = JSON.parse(rawEvent.data) as Record<string, unknown>;
        } catch {
          parsedPayload = { raw: rawEvent.data };
        }

        const item: ResearchStreamEvent = {
          id,
          type: eventType,
          payload: parsedPayload,
          ts:
            typeof parsedPayload.ts === "string"
              ? parsedPayload.ts
              : new Date().toISOString(),
        };

        setEvents((prev) => [...prev, item]);

        if (eventType === "completed" || eventType === "failed" || eventType === "cancelled") {
          setRawStatus("closed");
          es.close();
        }
      };

      KNOWN_EVENT_TYPES.forEach((evType) => {
        es.addEventListener(evType, handleNamedEvent(evType) as EventListener);
      });

      es.onmessage = (rawEvent: MessageEvent) => {
        if (isClosedByCleanup) return;
        const id = rawEvent.lastEventId || String(Date.now());
        recordEventId(id);

        let parsedPayload: Record<string, unknown> = {};
        let inferredType: ResearchEventType = "agent_started";
        try {
          parsedPayload = JSON.parse(rawEvent.data) as Record<string, unknown>;
          if (
            typeof parsedPayload.type === "string" &&
            KNOWN_EVENT_TYPES.includes(parsedPayload.type as ResearchEventType)
          ) {
            inferredType = parsedPayload.type as ResearchEventType;
          }
        } catch {
          parsedPayload = { raw: rawEvent.data };
        }

        const item: ResearchStreamEvent = {
          id,
          type: inferredType,
          payload: parsedPayload,
          ts:
            typeof parsedPayload.ts === "string"
              ? parsedPayload.ts
              : new Date().toISOString(),
        };

        setEvents((prev) => [...prev, item]);
      };

      es.onerror = () => {
        if (isClosedByCleanup) return;
        es.close();
        reconnectAttempts += 1;
        setRawStatus("reconnecting");
        setError("SSE bağlantısı kesildi, yeniden bağlanılıyor...");
        const delayMs = Math.min(1000 * 2 ** Math.min(reconnectAttempts - 1, 4), 10000);
        reconnectTimer = setTimeout(connect, delayMs);
      };
    };

    const initTimer = setTimeout(() => {
      setLastEventId(startingId);
      setEvents([]);
      setError(null);
      connect();
    }, 0);

    return () => {
      isClosedByCleanup = true;
      clearTimeout(initTimer);
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
      }
      if (eventSource) {
        eventSource.close();
      }
    };
  }, [jobId, enabled, useMockStream, initialLastEventId]);

  const status = !jobId || !enabled ? "idle" : rawStatus;
  const activeEvents = !jobId || !enabled ? [] : events;
  const activeError = !jobId || !enabled ? null : error;

  return { events: activeEvents, lastEventId, status, error: activeError };
}
