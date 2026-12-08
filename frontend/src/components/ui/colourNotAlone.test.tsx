/** WCAG 1.4.1: colour must never be the only way a state is conveyed. Each state below
 * must be readable with the colour stripped: in words, with an icon as a bonus. */
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StatusBadge } from './StatusBadge';
import { BudgetPanel } from '@/components/trip/BudgetPanel';
import { RiskCardItem } from '@/components/risk/RiskCardItem';
import * as api from '@/services/api';
import type { NodeStatus, RiskCardData } from '@/types';

vi.mock('@/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/services/api')>();
  return { ...actual, getBudgetPlan: vi.fn(), applyBudgetMove: vi.fn() };
});

const STATUSES: NodeStatus[] = ['healthy', 'delayed', 'at-risk', 'broken', 'cancelled', 'recovered'];

describe('colour is never the only signal', () => {
  it('every booking status has its own words, so no two are told apart by colour alone', () => {
    const labels = STATUSES.map((status) => {
      const { container, unmount } = render(<StatusBadge status={status} />);
      const text = container.textContent?.trim() ?? '';
      expect(container.querySelector('svg[aria-hidden="true"]'), `${status} has a decorative icon`).not.toBeNull();
      unmount();
      return text;
    });
    expect(labels.every((l) => l.length > 0)).toBe(true);
    expect(new Set(labels).size).toBe(STATUSES.length);
  });

  it.each([
    ['within_budget', /Within budget/],
    ['fixable', /Over budget - fixable/],
    ['unachievable', /Over budget - cannot be closed/],
  ] as const)('the budget status %s is written out', async (status, words) => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue({
      tripId: 't', budget: 100, totalCost: 150, gap: status === 'within_budget' ? -10 : 50, status, projectedTotal: 150, remainingGap: 0,
      fixedCost: 100, flexibleCost: 50, estimatedCost: 150, bookedCost: 0, categories: [], recommended: [], options: [],
    });
    render(<BudgetPanel tripId="t" initialBudget={100} />);
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it('over and under budget are stated in words as well as shown in red or green', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue({
      tripId: 't', budget: 100, totalCost: 150, gap: 50, status: 'fixable', projectedTotal: 100, remainingGap: 0,
      fixedCost: 100, flexibleCost: 50, estimatedCost: 150, bookedCost: 0, categories: [], recommended: [], options: [],
    });
    render(<BudgetPanel tripId="t" initialBudget={100} />);
    expect(await screen.findByText('₹50 over')).toBeInTheDocument();
  });

  it('a risk is a number and a type, with the live observation in words', () => {
    const card: RiskCardData = {
      nodeId: 'n', nodeLabel: 'Leh → Delhi', riskType: 'TIGHT CONNECTION RISK', riskLevel: 'high', riskPercent: 72,
      historicalRisk: 'Elevated', downstreamImpact: 1, recommendation: 'Leave earlier.', liveSignal: 'Live: IXL departures averaging 60 min late',
    };
    render(<ul><RiskCardItem card={card} /></ul>);
    expect(screen.getByText('72%')).toBeInTheDocument();
    expect(screen.getByText('TIGHT CONNECTION RISK')).toBeInTheDocument();
    expect(screen.getByText(/^Live:/)).toBeInTheDocument();
  });
});
