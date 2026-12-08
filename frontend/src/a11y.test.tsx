/** Automated accessibility audit (axe-core) of the components built or changed in this
 * work. It catches structural problems (unlabelled controls, invalid ARIA, bad roles
 * and lists). It does NOT replace a keyboard and screen-reader pass, and it cannot see
 * colour contrast; contrast must be checked by hand in a browser. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { a11yViolations } from '@/test/axe';
import { AiNotice } from '@/components/ai/AiNotice';
import { BudgetPanel } from '@/components/trip/BudgetPanel';
import { RiskCardItem } from '@/components/risk/RiskCardItem';
import { MobileNav } from '@/components/layout/MobileNav';
import { Drawer } from '@/components/ui/Drawer';
import { Modal } from '@/components/ui/Modal';
import { StatusBadge } from '@/components/ui/StatusBadge';
import { SocialSignalsTicker } from '@/components/digitaltwin/SocialSignalsTicker';
import { Sidebar } from '@/components/layout/Sidebar';
import * as AppContextModule from '@/store/AppContext';
import * as api from '@/services/api';
import * as RouterModule from '@/lib/router';
import type { RiskCardData } from '@/types';

vi.mock('@/lib/router', () => ({ useRouter: vi.fn() }));
vi.mock('@/store/AppContext', () => ({ useApp: vi.fn() }));
vi.mock('@/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/services/api')>();
  return { ...actual, getBudgetPlan: vi.fn(), applyBudgetMove: vi.fn() };
});

const plan: api.BudgetPlan = {
  tripId: 't1', budget: 50000, totalCost: 59300, gap: 9300, status: 'unachievable', projectedTotal: 56400, remainingGap: 6400,
  fixedCost: 56400, flexibleCost: 2900, estimatedCost: 40000, bookedCost: 19300,
  categories: [{ category: 'flight', cost: 17000, share: 0.29 }, { category: 'activity', cost: 2900, share: 0.05 }],
  recommended: [
    { nodeId: 'a1', kind: 'swap', title: 'Pangong Lake Kayaking', saving: 800, newTitle: 'Pangong Lake', newCost: 1000, tradeoff: 'Same slot.' },
    { nodeId: 'a2', kind: 'drop', title: 'Alchi Monastery', saving: 500, newTitle: null, newCost: null, tradeoff: 'Removes it.' },
  ],
  options: [],
};

beforeEach(() => {
  vi.mocked(RouterModule.useRouter).mockReturnValue({ route: 'dashboard', navigate: vi.fn() } as unknown as ReturnType<typeof RouterModule.useRouter>);
  vi.mocked(api.getBudgetPlan).mockResolvedValue(plan);
  vi.mocked(AppContextModule.useApp).mockReturnValue({ phase: 'idle', trip: { nodes: [] } } as unknown as ReturnType<typeof AppContextModule.useApp>);
});

const card: RiskCardData = {
  nodeId: 'n1', nodeLabel: 'Leh → Delhi', riskType: 'TIGHT CONNECTION RISK', riskLevel: 'medium', riskPercent: 52,
  historicalRisk: 'Elevated', downstreamImpact: 1, recommendation: 'Leave earlier.', liveSignal: 'Live: IXL departures averaging 60 min late',
};

describe('the audit itself', () => {
  it('actually fails on a control with no accessible name and an image with no alt text', async () => {
    render(<div><button><svg aria-hidden="true" /></button><img src="x.png" /></div>);
    const found = await a11yViolations();
    expect(found.some((v) => v.startsWith('button-name'))).toBe(true);
    expect(found.some((v) => v.startsWith('image-alt'))).toBe(true);
  });
});

describe('axe: no structural accessibility violations', () => {
  it('AiNotice', async () => {
    render(<AiNotice notice="Today's AI limit has been reached; answering with built-in reasoning." />);
    expect(await a11yViolations()).toEqual([]);
  });

  it('RiskCardItem, with and without a live signal', async () => {
    const { rerender } = render(<ul><RiskCardItem card={card} /></ul>);
    expect(await a11yViolations()).toEqual([]);
    rerender(<ul><RiskCardItem card={{ ...card, liveSignal: null }} /></ul>);
    expect(await a11yViolations()).toEqual([]);
  });

  it('MobileNav', async () => {
    render(<MobileNav onOpenMenu={() => {}} />);
    expect(await a11yViolations()).toEqual([]);
  });

  it('every status badge', async () => {
    const statuses = ['healthy', 'delayed', 'at-risk', 'broken', 'cancelled', 'recovered'] as const;
    render(<div>{statuses.map((s) => <StatusBadge key={s} status={s} />)}</div>);
    expect(await a11yViolations()).toEqual([]);
  });

  it('the phone navigation menu (open)', async () => {
    const { container } = render(<Sidebar mobileOpen onCloseMobile={() => {}} />);
    // On a phone the desktop rail is `display: none` (class `hidden md:flex`), so it
    // is not in the accessibility tree. jsdom applies no CSS, so say so explicitly;
    // otherwise both copies of the navigation count as duplicate landmarks.
    container.querySelector('aside.hidden')?.setAttribute('hidden', '');
    expect(await a11yViolations()).toEqual([]);
  });

  it('Drawer (open)', async () => {
    render(<Drawer open onClose={() => {}} title="Grand Dragon" subtitle="Hotel · Leh"><button>Ask AI</button></Drawer>);
    expect(await a11yViolations()).toEqual([]);
  });

  it('Modal (open), the confirmation pattern', async () => {
    render(<Modal open onClose={() => {}} title="Remove this booking?" subtitle="This cannot be undone."><button>Confirm</button></Modal>);
    expect(await a11yViolations()).toEqual([]);
  });

  it('BudgetPanel: the result, then with a confirmation open, then with an error', async () => {
    const { container } = render(<BudgetPanel tripId="t1" initialBudget={50000} />);
    await screen.findByText(/cannot be closed/i);
    expect(await a11yViolations(container)).toEqual([]);

    fireEvent.click(screen.getByRole('button', { name: /Apply: swap/ }));
    expect(screen.getByText(/This changes your itinerary/)).toBeInTheDocument();
    expect(await a11yViolations(container)).toEqual([]);

    vi.mocked(api.applyBudgetMove).mockRejectedValue(new Error('Resolve the active disruption first.'));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, apply' }));
    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
    expect(await a11yViolations(container)).toEqual([]);
  });

  it('SocialSignalsTicker with a link and without one', async () => {
    const feed = (url: string | null) => ({
      tripId: 't1', overallSentiment: -0.5, summary: 'x',
      signals: [{ id: 's1', type: 'weather_warning', location: 'Leh', lat: 34.1, lng: 77.5, nodeIds: ['n1'], urgency: 'high', sentiment: -0.5, intensity: 0.7, text: 'Heavy snow, roads closed near Leh', minutesAgo: 5, source: 'mastodon', url }],
    } as unknown as api.SocialSignals);
    const { rerender } = render(<SocialSignalsTicker tripId="t1" scenario={feed('https://mastodon.social/@a/1')} />);
    expect(await a11yViolations()).toEqual([]);
    rerender(<SocialSignalsTicker tripId="t1" scenario={feed(null)} />);
    expect(await a11yViolations()).toEqual([]);
  });
});
