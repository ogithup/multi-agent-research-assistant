"use client";

import React, { useState } from "react";

export interface PlanStepItem {
  id?: string;
  question: string;
  queries?: string[];
}

export type PlanSubQuestion = PlanStepItem;

interface PlanCardProps {
  steps?: PlanStepItem[];
  subQuestions?: PlanSubQuestion[];
  onApprovePlan?: (updatedSteps: PlanStepItem[]) => void;
  approved?: boolean;
  className?: string;
}

function buildQueriesFromQuestion(question: string, existing?: string[]): string[] {
  const cleaned = question
    .replace(/[?!.,;:()[\]{}"']/g, " ")
    .split(/\s+/)
    .map((w) => w.trim().toLowerCase())
    .filter((w) => w.length >= 3);

  const uniqueWords = Array.from(new Set(cleaned)).slice(0, 4);
  if (uniqueWords.length === 0) {
    return existing && existing.length > 0 ? existing : ["arastirma"];
  }

  const primary = uniqueWords.join(" ");
  const secondary = uniqueWords.slice(0, 2).join(" ");
  return Array.from(
    new Set([primary, ...(secondary && secondary !== primary ? [secondary] : [])])
  );
}

function normalizeItems(items: PlanStepItem[]): PlanStepItem[] {
  return items.map((s, idx) => ({
    id: s.id ?? `step-${idx + 1}`,
    question: s.question,
    queries:
      s.queries && s.queries.length > 0
        ? s.queries
        : buildQueriesFromQuestion(s.question),
  }));
}

interface PlanCardInnerProps {
  initialItems: PlanStepItem[];
  onApprovePlan?: (updatedSteps: PlanStepItem[]) => void;
  approved: boolean;
  className: string;
}

function PlanCardInner({
  initialItems,
  onApprovePlan,
  approved,
  className,
}: PlanCardInnerProps) {
  const [draftSteps, setDraftSteps] = useState<PlanStepItem[]>(initialItems);
  const [isApproved, setIsApproved] = useState<boolean>(approved);

  function handleQuestionChange(index: number, nextQuestion: string) {
    setIsApproved(false);
    setDraftSteps((prev) =>
      prev.map((item, idx) => {
        if (idx !== index) return item;
        return {
          ...item,
          question: nextQuestion,
          queries: buildQueriesFromQuestion(nextQuestion, item.queries),
        };
      })
    );
  }

  function handleQueryEdit(stepIndex: number, rawQueries: string) {
    setIsApproved(false);
    const parsed = rawQueries
      .split(",")
      .map((q) => q.trim())
      .filter(Boolean);
    setDraftSteps((prev) =>
      prev.map((item, idx) =>
        idx === stepIndex ? { ...item, queries: parsed } : item
      )
    );
  }

  function handleApprove() {
    setIsApproved(true);
    onApprovePlan?.(draftSteps);
  }

  return (
    <section
      className={`space-y-4 rounded-xl border bg-card p-5 shadow-sm ${className}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
        <div>
          <h2 className="text-lg font-semibold">Araştırma Planı ve Arama Kelimeleri</h2>
          <p className="text-xs text-muted-foreground">
            Adım sorusunu değiştirdiğinde arama kelimeleri otomatik güncellenir; dilersen elle de düzenleyebilirsin.
          </p>
        </div>
        <span
          className={`rounded-full px-2.5 py-1 text-xs font-medium ${
            isApproved
              ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
              : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
          }`}
        >
          {isApproved ? "Plan Onaylandı" : "Onay Bekliyor"}
        </span>
      </div>

      <ol className="space-y-4">
        {draftSteps.map((item, idx) => (
          <li
            key={item.id ?? idx}
            className="space-y-2.5 rounded-lg border bg-background p-4"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase text-muted-foreground">
                Adım {idx + 1}
              </span>
            </div>

            <div className="space-y-1">
              <label className="block text-xs font-medium text-muted-foreground">
                Adım Sorusu
              </label>
              <input
                type="text"
                value={item.question}
                onChange={(e) => handleQuestionChange(idx, e.target.value)}
                className="w-full rounded-lg border bg-card px-3 py-2 text-sm font-medium outline-none focus:ring-2 focus:ring-primary/40"
              />
            </div>

            {item.queries && item.queries.length > 0 && (
              <div className="mt-1 flex flex-wrap gap-1.5">
                {item.queries.map((q) => (
                  <span
                    key={q}
                    className="rounded border bg-card px-2 py-0.5 font-mono text-xs text-muted-foreground"
                  >
                    {q}
                  </span>
                ))}
              </div>
            )}

            <div className="space-y-1">
              <label className="block text-xs font-medium text-muted-foreground">
                Arama Kelimeleri (virgülle ayrılmış)
              </label>
              <input
                type="text"
                value={(item.queries ?? []).join(", ")}
                onChange={(e) => handleQueryEdit(idx, e.target.value)}
                className="w-full rounded-lg border bg-card px-3 py-1.5 font-mono text-xs outline-none focus:ring-2 focus:ring-primary/40"
              />
            </div>
          </li>
        ))}
      </ol>

      <div className="flex flex-wrap items-center justify-end gap-3 pt-2">
        <button
          type="button"
          onClick={handleApprove}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90"
        >
          {isApproved ? "Planı Güncel Onayla" : "Planı Onayla"}
        </button>
      </div>
    </section>
  );
}

function ReadOnlyPlanCard({ items, className }: { items: PlanStepItem[]; className: string }) {
  return (
    <section className={`space-y-3 rounded-lg border p-4 ${className}`}>
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Araştırma Planı (Salt Okunur)</h2>
        <span className="text-xs text-muted-foreground">{items.length} alt soru</span>
      </div>

      {items.length === 0 ? (
        <p className="text-xs text-muted-foreground">Planner ajanı alt soruları oluşturuyor...</p>
      ) : (
        <ol className="space-y-2 text-sm">
          {items.map((item, idx) => (
            <li key={item.id || idx} className="rounded-md border bg-muted/30 p-3">
              <div className="font-medium">
                {idx + 1}. {item.question}
              </div>
              {item.queries && item.queries.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {item.queries.map((q) => (
                    <span
                      key={q}
                      className="rounded border bg-background px-2 py-0.5 font-mono text-xs text-muted-foreground"
                    >
                      {q}
                    </span>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/** Salt okunur görünüm varsayılandır; `onApprovePlan` verilirse plan düzenlenip onaylanabilir. */
export function PlanCard({
  steps,
  subQuestions,
  onApprovePlan,
  approved = false,
  className = "",
}: PlanCardProps) {
  const sourceItems = subQuestions ?? steps ?? [];
  if (!onApprovePlan) {
    return <ReadOnlyPlanCard items={sourceItems} className={className} />;
  }
  const normalized = normalizeItems(sourceItems);
  const resetKey = `${approved ? "1" : "0"}:${normalized
    .map((s) => `${s.question}|${(s.queries ?? []).join(",")}`)
    .join(";")}`;

  return (
    <PlanCardInner
      key={resetKey}
      initialItems={normalized}
      onApprovePlan={onApprovePlan}
      approved={approved}
      className={className}
    />
  );
}

export default PlanCard;
