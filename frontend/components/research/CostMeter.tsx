"use client";

export interface CostMeterProps {
  costUsd: number;
  tokens: number;
  budgetUsd?: number;
}

export function CostMeter({ costUsd, tokens, budgetUsd = 1.0 }: CostMeterProps) {
  const ratio = budgetUsd > 0 ? Math.min((costUsd / budgetUsd) * 100, 100) : 0;

  return (
    <section className="space-y-2 surface p-4">
      <div className="flex items-center justify-between text-xs">
        <span className="text-sm font-semibold text-foreground">Maliyet ve Token Sayacı</span>
        <span className="font-mono text-muted-foreground">
          ${costUsd.toFixed(3)} / ${budgetUsd.toFixed(2)}
        </span>
      </div>

      <div className="h-2.5 w-full overflow-hidden rounded-full bg-muted">
        <div
          className="brand-gradient h-full rounded-full transition-all duration-300"
          style={{ width: `${ratio}%` }}
        />
      </div>

      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <span>Toplam Token: {tokens.toLocaleString("tr-TR")}</span>
        <span>%{ratio.toFixed(0)} bütçe</span>
      </div>
    </section>
  );
}
