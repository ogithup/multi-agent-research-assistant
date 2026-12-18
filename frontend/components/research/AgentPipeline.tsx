import { ChevronRight, FileSearch, Gavel, ListTree, NotebookPen, Search, Sigma } from "lucide-react";

const STEPS = [
  { name: "Planner", desc: "Alt sorular", icon: ListTree },
  { name: "Searcher", desc: "Paralel arama", icon: Search },
  { name: "Reader", desc: "Kaynak okuma", icon: FileSearch },
  { name: "Analyst", desc: "Karşılaştırma", icon: Sigma },
  { name: "Critic", desc: "Atıf denetimi", icon: Gavel },
  { name: "Writer", desc: "Kaynaklı rapor", icon: NotebookPen },
] as const;

/** Ana sayfadaki ajan hattı özeti: Planner → … → Writer. */
export function AgentPipeline() {
  return (
    <ol className="flex flex-wrap items-center gap-1.5" aria-label="Ajan hattı">
      {STEPS.map((step, i) => (
        <li key={step.name} className="flex items-center gap-1.5">
          <span title={step.desc} className="flex items-center gap-2 rounded-full border bg-card/80 py-1 pl-1 pr-3 shadow-sm">
            <span className="flex size-6 items-center justify-center rounded-full bg-accent text-accent-foreground">
              <step.icon className="size-3.5" />
            </span>
            <span className="text-xs font-medium">{step.name}</span>
            <span className="hidden text-[11px] text-muted-foreground 2xl:inline">{step.desc}</span>
          </span>
          {i < STEPS.length - 1 && (
            <ChevronRight aria-hidden className="size-3.5 text-muted-foreground/70" />
          )}
        </li>
      ))}
    </ol>
  );
}
