import { useEffect, useState } from 'react';
import * as api from '@/services/api';
import { formatApiError } from '@/lib/apiErrors';
import { formatINR } from '@/lib/journey';
import { cn } from '@/lib/utils';
import { ArrowRight, CheckCircle2, CircleAlert, Scissors, Shuffle, WalletCards } from 'lucide-react';

interface BudgetPanelProps {
  tripId: string;
  /** Budget to analyse straight away (e.g. the one typed into the planner). */
  initialBudget?: number | null;
  /** Called after a saving has been applied, so the caller can reload the trip. */
  onApplied?: () => void;
}

const STATUS_COPY: Record<api.BudgetPlan['status'], { label: string; cls: string; icon: typeof CheckCircle2 }> = {
  within_budget: { label: 'Within budget', cls: 'bg-safe-light text-safe', icon: CheckCircle2 },
  fixable: { label: 'Over budget - fixable', cls: 'bg-brand-light text-brand', icon: Shuffle },
  unachievable: { label: 'Over budget - cannot be closed', cls: 'bg-danger/10 text-danger', icon: CircleAlert },
};

/** Compares the trip's real cost with a budget and lists the least disruptive
 * ways to close the gap. Everything shown comes from the backend budget
 * engine, which only suggests changes the itinerary data actually supports. */
export function BudgetPanel({ tripId, initialBudget, onApplied }: BudgetPanelProps) {
  const [input, setInput] = useState(initialBudget ? String(initialBudget) : '');
  const [plan, setPlan] = useState<api.BudgetPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Changing a booking needs a yes: the move waiting for one, and whether it is being applied.
  const [confirming, setConfirming] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);

  const apply = async (move: api.BudgetMove) => {
    setApplying(true);
    setError(null);
    try {
      await api.applyBudgetMove(tripId, { nodeId: move.nodeId, kind: move.kind, newTitle: move.newTitle });
      setConfirming(null);
      onApplied?.();
      await run(input);
    } catch (e) {
      setError(formatApiError(e, 'Could not apply that change.'));
    } finally {
      setApplying(false);
    }
  };

  const run = async (raw: string) => {
    const budget = Number(raw);
    if (!Number.isFinite(budget) || budget <= 0) {
      setError('Enter a budget greater than zero.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setPlan(await api.getBudgetPlan(tripId, budget));
    } catch (e) {
      setPlan(null);
      setError(formatApiError(e, 'Could not analyse the budget.'));
    } finally {
      setBusy(false);
    }
  };

  // Re-analyse when the trip changes, or when a budget is handed in.
  useEffect(() => {
    setPlan(null);
    setError(null);
    if (initialBudget) {
      setInput(String(initialBudget));
      void run(String(initialBudget));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tripId, initialBudget]);

  const status = plan ? STATUS_COPY[plan.status] : null;
  const StatusIcon = status?.icon;

  return (
    <section className="card p-5" aria-labelledby="budget-title">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="budget-title" className="section-title flex items-center gap-2"><WalletCards className="h-5 w-5 text-brand" /> Budget check</h2>
          <p className="text-sm text-ink-muted">Costs are the itinerary&apos;s own estimates, not live prices.</p>
        </div>
        <div className="flex items-end gap-2">
          <label className="text-xs font-semibold text-ink-soft">
            Budget (₹)
            <input
              type="number"
              min={1}
              inputMode="numeric"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') void run(input); }}
              className="mt-1 block w-40 rounded-xl border border-line px-3 py-2 text-sm text-ink"
              placeholder="e.g. 50000"
            />
          </label>
          <button onClick={() => void run(input)} disabled={busy} className="btn-primary">{busy ? 'Checking…' : 'Check'}</button>
        </div>
      </div>

      {error && <p role="alert" className="mt-4 text-sm text-danger">{error}</p>}

      {plan && status && StatusIcon && (
        <div className="mt-5 space-y-5">
          <div className="flex flex-wrap items-center gap-3">
            <span className={cn('pill', status.cls)}><StatusIcon className="h-3.5 w-3.5" />{status.label}</span>
            <span className="text-sm text-ink">
              Trip costs <strong>{formatINR(plan.totalCost)}</strong> against a budget of <strong>{formatINR(plan.budget)}</strong>
              {plan.gap > 0 ? <> - <strong className="text-danger">{formatINR(plan.gap)} over</strong>.</> : <> - <strong className="text-safe">{formatINR(-plan.gap)} to spare</strong>.</>}
            </span>
          </div>

          <div>
            <div className="flex h-3 overflow-hidden rounded-full bg-canvas" role="img" aria-label="Cost split by category">
              {plan.categories.map((c, i) => (
                <div key={c.category} style={{ width: `${c.share * 100}%` }} className={cn('h-full', ['bg-brand', 'bg-cyan-400', 'bg-amber-400', 'bg-safe', 'bg-ink-soft'][i % 5])} title={`${c.category}: ${formatINR(c.cost)}`} />
              ))}
            </div>
            <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
              {plan.categories.map((c) => <li key={c.category}><span className="font-semibold capitalize text-ink">{c.category}</span> {formatINR(c.cost)}</li>)}
            </ul>
            <p className="mt-2 text-xs text-ink-muted">
              {formatINR(plan.fixedCost)} is flights, transfers and stays (no cheaper substitute in the data); only {formatINR(plan.flexibleCost)} is optional activities.
            </p>
            <p className="mt-1 text-xs text-ink-muted">
              {plan.estimatedCost > 0 && <>{formatINR(plan.estimatedCost)} is a template estimate, not a live price. </>}
              {plan.bookedCost > 0 && <>{formatINR(plan.bookedCost)} comes from your own bookings.</>}
            </p>
          </div>

          {plan.status !== 'within_budget' && (
            <div>
              <h3 className="text-sm font-bold text-ink">
                {plan.status === 'fixable' ? 'Least disruptive way to close the gap' : `Best we can do - still ${formatINR(plan.remainingGap)} over`}
              </h3>
              {plan.recommended.length === 0 ? (
                <p className="mt-2 text-sm text-ink-muted">No savings are available in this itinerary.</p>
              ) : (
                <ul className="mt-2 divide-y divide-line rounded-2xl border border-line">
                  {plan.recommended.map((m) => (
                    <li key={m.nodeId} className="flex flex-wrap items-center gap-3 p-3">
                      <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-light text-brand">{m.kind === 'swap' ? <Shuffle className="h-4 w-4" /> : <Scissors className="h-4 w-4" />}</span>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5 text-sm font-semibold text-ink">
                          {m.title}{m.newTitle && <><ArrowRight className="h-3.5 w-3.5 text-ink-muted" />{m.newTitle}</>}
                        </div>
                        <div className="text-xs text-ink-muted">{m.tradeoff}</div>
                      </div>
                      <span className="pill bg-safe-light text-safe">saves {formatINR(m.saving)}</span>
                      {confirming === m.nodeId ? (
                        <div className="flex w-full flex-wrap items-center gap-2 rounded-xl bg-canvas p-2.5 text-xs text-ink">
                          <span className="font-medium">
                            {m.kind === 'swap' ? `Swap to ${m.newTitle}?` : `Remove ${m.title}?`} This changes your itinerary.
                          </span>
                          <button onClick={() => void apply(m)} disabled={applying} className="btn-primary">{applying ? 'Applying…' : 'Yes, apply'}</button>
                          <button onClick={() => setConfirming(null)} disabled={applying} className="btn-ghost">Cancel</button>
                        </div>
                      ) : (
                        <button onClick={() => setConfirming(m.nodeId)} className="btn-outline" aria-label={`Apply: ${m.kind === 'swap' ? `swap ${m.title} for ${m.newTitle}` : `remove ${m.title}`}`}>Apply</button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-2 text-xs text-ink-muted">Nothing changes until you apply a saving and confirm it.</p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
