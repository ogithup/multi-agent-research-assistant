"use client";

export interface LiveSourceItem {
  source_id: string;
  title: string;
  url: string;
}

export interface SourceListProps {
  sources: LiveSourceItem[];
}

export function SourceList({ sources }: SourceListProps) {
  return (
    <section className="space-y-3 surface p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Bulunan Kaynaklar</h2>
        <span className="text-xs text-muted-foreground">{sources.length} kaynak</span>
      </div>

      {sources.length === 0 ? (
        <p className="text-xs text-muted-foreground">Henüz kaynak eklenmedi...</p>
      ) : (
        <ul className="space-y-2 text-xs">
          {sources.map((src, idx) => (
            <li key={src.source_id || `${src.url}-${idx}`} className="flex gap-2.5 rounded-lg border bg-background p-2.5">
              <span className="flex size-5 shrink-0 items-center justify-center rounded-md bg-accent font-mono text-[10px] font-semibold text-accent-foreground">{idx + 1}</span>
              <div className="min-w-0">
              <div className="font-medium text-foreground">{src.title || src.url}</div>
              {src.url && (
                <a
                  href={src.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-0.5 block truncate text-muted-foreground underline underline-offset-4 hover:text-primary"
                >
                  {src.url}
                </a>
              )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
