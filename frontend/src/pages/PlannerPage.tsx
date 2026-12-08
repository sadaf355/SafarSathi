import { useEffect, useMemo, useState } from 'react';
import * as api from '@/services/api';
import { useApp } from '@/store/AppContext';
import { useRouter } from '@/lib/router';
import { useToast } from '@/components/ui/ToastProvider';
import { PageHero } from '@/components/layout/PageHero';
import { BudgetPanel } from '@/components/trip/BudgetPanel';
import { formatApiError } from '@/lib/apiErrors';
import { formatINR } from '@/lib/journey';
import { cn } from '@/lib/utils';
import { CalendarDays, Check, Sparkles, Wand2 } from 'lucide-react';

const today = () => new Date().toISOString().slice(0, 10);

export function PlannerPage() {
  const { trip, switchTrip } = useApp();
  const { navigate } = useRouter();
  const { addToast } = useToast();

  const [options, setOptions] = useState<api.PlannerOptions | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [destination, setDestination] = useState('');
  const [origin, setOrigin] = useState('');
  const [days, setDays] = useState<number | null>(null);
  const [startDate, setStartDate] = useState(today());
  const [name, setName] = useState('');
  const [budget, setBudget] = useState('');
  const [interests, setInterests] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<api.PlannedTrip | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.getPlannerOptions()
      .then((o) => {
        if (cancelled) return;
        setOptions(o);
        setDestination((d) => d || o.destinations[0]?.key || '');
      })
      .catch((e) => { if (!cancelled) setOptionsError(formatApiError(e, 'Could not load planner options.')); });
    return () => { cancelled = true; };
  }, []);

  const selected = useMemo(() => options?.destinations.find((d) => d.key === destination), [options, destination]);
  // Each destination has its own starting cities and trip lengths: whenever it
  // changes, fall back to its defaults so the form can never hold a combination the
  // planner would refuse.
  useEffect(() => {
    if (!selected) return;
    setOrigin(selected.origins.find((o) => o.default)?.code ?? selected.origins[0]?.code ?? '');
    setDays(selected.lengthDays);
  }, [selected]);
  const toggle = (interest: string) =>
    setInterests((cur) => (cur.includes(interest) ? cur.filter((i) => i !== interest) : [...cur, interest]));

  const generate = async () => {
    if (!destination) return;
    setBusy(true);
    try {
      const budgetNumber = budget.trim() ? Number(budget) : undefined;
      const planned = await api.generatePlan({
        destination,
        startDate,
        name: name.trim() || undefined,
        origin: origin || undefined,
        days: days ?? undefined,
        budget: budgetNumber && budgetNumber > 0 ? budgetNumber : undefined,
        interests,
      });
      setResult(planned);
      switchTrip(planned.trip.id);
      addToast('success', 'Trip planned', `${planned.trip.name} is saved and now monitored for disruptions.`);
    } catch (e) {
      addToast('error', 'Could not plan the trip', formatApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const activeTripId = result?.trip.id ?? trip.id;

  return (
    <div className="animate-fade-in">
      <PageHero
        crumbs={[{ label: 'Plan & Budget' }]}
        title="Plan & Budget"
        subtitle="Plan it, check the budget, then let Safar Sathi protect it."
        description="Tell us what you enjoy and we build a day-by-day itinerary around it - already wired into the dependency graph, so disruptions and recovery work from the first minute."
      />
      <div className="relative z-10 space-y-6">
        <section className="card p-5" aria-labelledby="planner-title">
          <h2 id="planner-title" className="section-title flex items-center gap-2"><Wand2 className="h-5 w-5 text-brand" /> New trip</h2>
          {optionsError && <p role="alert" className="mt-3 text-sm text-danger">{optionsError}</p>}
          {!options && !optionsError && <p className="mt-3 text-sm text-ink-muted">Loading…</p>}
          {options && (
            <div className="mt-4 space-y-5">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
                <label className="text-xs font-semibold text-ink-soft">Destination
                  <select value={destination} onChange={(e) => setDestination(e.target.value)} className="mt-1 block w-full rounded-xl border border-line px-3 py-2 text-sm text-ink">
                    {options.destinations.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
                  </select>
                </label>
                <label className="text-xs font-semibold text-ink-soft">Start date
                  <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="mt-1 block w-full rounded-xl border border-line px-3 py-2 text-sm text-ink" />
                </label>
                <label className="text-xs font-semibold text-ink-soft">Starting from
                  <select value={origin} onChange={(e) => setOrigin(e.target.value)} className="mt-1 block w-full rounded-xl border border-line px-3 py-2 text-sm text-ink">
                    {selected?.origins.map((o) => <option key={o.code} value={o.code}>{o.city} ({o.code})</option>)}
                  </select>
                </label>
                <label className="text-xs font-semibold text-ink-soft">Trip length
                  <select value={days ?? ''} onChange={(e) => setDays(Number(e.target.value))} className="mt-1 block w-full rounded-xl border border-line px-3 py-2 text-sm text-ink">
                    {selected && Array.from({ length: selected.lengthDays - selected.minDays + 1 }, (_, i) => selected.minDays + i).map((n) => (
                      <option key={n} value={n}>{n} days</option>
                    ))}
                  </select>
                </label>
                <label className="text-xs font-semibold text-ink-soft">Trip name (optional)
                  <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder={selected ? `${selected.name} trip` : ''} className="mt-1 block w-full rounded-xl border border-line px-3 py-2 text-sm text-ink" />
                </label>
                <label className="text-xs font-semibold text-ink-soft">Budget in ₹ (optional)
                  <input type="number" min={1} value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="e.g. 50000" className="mt-1 block w-full rounded-xl border border-line px-3 py-2 text-sm text-ink" />
                </label>
              </div>

              <div>
                <div className="text-xs font-semibold text-ink-soft">What do you enjoy?</div>
                <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Interests">
                  {options.interests.map((interest) => {
                    const on = interests.includes(interest);
                    return (
                      <button key={interest} type="button" aria-pressed={on} onClick={() => toggle(interest)}
                        className={cn('pill border px-3 py-1.5 text-xs transition', on ? 'border-brand bg-brand-light text-brand' : 'border-line bg-white text-ink-soft hover:border-brand/40')}>
                        {on && <Check className="h-3.5 w-3.5" />}{interest}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <button onClick={generate} disabled={busy || !destination || !startDate} className="btn-primary"><Sparkles className="h-4 w-4" /> {busy ? 'Planning…' : 'Plan my trip'}</button>
                {selected && <span className="flex items-center gap-1.5 text-xs text-ink-muted"><CalendarDays className="h-4 w-4" />{selected.costNote}</span>}
              </div>
            </div>
          )}
        </section>

        {result && (
          <section className="card p-5" aria-labelledby="result-title">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 id="result-title" className="section-title">{result.trip.name}</h2>
                <p className="text-sm text-ink-muted">{result.trip.route} · {result.days} days · {result.trip.startDate} - {result.trip.endDate} · estimated {formatINR(result.estimatedCost)}</p>
              </div>
              <div className="flex gap-2">
                <button onClick={() => navigate('trip')} className="btn-outline">View itinerary</button>
                <button onClick={() => navigate('dashboard')} className="btn-ghost">Open dashboard</button>
              </div>
            </div>
            <h3 className="mt-4 text-sm font-bold text-ink">Why this plan</h3>
            <ol className="mt-2 space-y-1 text-sm text-ink-muted">
              {result.planningTrace.map((line, i) => <li key={i} className="flex gap-2"><span className="text-brand">•</span><span>{line}</span></li>)}
            </ol>
          </section>
        )}

        {activeTripId ? (
          <BudgetPanel tripId={activeTripId} initialBudget={result?.budget ?? null} onApplied={() => switchTrip(activeTripId)} />
        ) : (
          <p className="text-sm text-ink-muted">Plan or select a trip to check its budget.</p>
        )}
      </div>
    </div>
  );
}
