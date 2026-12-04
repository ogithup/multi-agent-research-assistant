"use client";

export interface PlanSubQuestion {
  id: string;
  question: string;
  queries?: string[];
  source_types?: string[];
}

export interface PlanCardProps {
  subQuestions: PlanSubQuestion[];
}

export function PlanCard({ subQuestions }: PlanCardProps) {
  return (
    <section className="space-y-3 rounded-lg border p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Araştırma Planı (Salt Okunur)</h2>
        <span className="text-xs text-muted-foreground">{subQuestions.length} alt soru</span>
      </div>

      {subQuestions.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          Planner ajanı alt soruları oluşturuyor...
        </p>
      ) : (
        <ol className="space-y-2 text-sm">
          {subQuestions.map((item, idx) => (
            <li key={item.id || idx} className="rounded-md border bg-muted/30 p-3">
              <div className="font-medium">
                {idx + 1}. {item.question}
              </div>
              {item.queries && item.queries.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {item.queries.map((q) => (
                    <span
                      key={q}
                      className="rounded bg-background px-2 py-0.5 font-mono text-xs text-muted-foreground border"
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
