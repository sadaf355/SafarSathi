import { riskTone, toneClasses } from '@/lib/status';
import { cn } from '@/lib/utils';
import type { RiskCardData } from '@/types';

/** One risk card. `liveSignal` appears only when a real observation (such as
 * airport departure delays) fed the score, so a plain heuristic score never
 * reads as live. */
export function RiskCardItem({ card: c }: { card: RiskCardData }) {
  return (
    <li className="rounded-xl border border-line p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold text-ink">{c.nodeLabel}</div>
          <div className="eyebrow mt-0.5">{c.riskType}</div>
        </div>
        <span className={cn('pill tabular-nums', toneClasses[riskTone[c.riskLevel] ?? 'muted'].pill)}>{c.riskPercent}%</span>
      </div>
      <p className="mt-2 text-xs text-ink-muted">{c.recommendation}</p>
      {c.liveSignal && <p className="mt-1.5 text-xs font-medium text-brand">{c.liveSignal}</p>}
    </li>
  );
}
