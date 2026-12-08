import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { BeforeAfterView } from './BeforeAfterView';
import * as AppContextModule from '@/store/AppContext';
import type { RecoveryOption } from '@/types';

vi.mock('@/store/AppContext', () => ({ useApp: vi.fn() }));

const applied = {
  id: 'r1', name: 'Rebook next available flight', tag: 'BEST BALANCE', tagColor: 'blue', description: 'x',
  costDelta: 5000, timeImpactMinutes: 120, refundRecovered: 0, bookingsPreserved: 7, totalBookings: 7, feasible: true, score: 80,
  changes: [
    { nodeId: 'a', nodeLabel: 'Leh → Delhi', changeType: 'rebooked', description: 'Rebooked to DirectFly DF-901, departing 08:00.', newStart: '2025-09-16T08:00:00', newEnd: '2025-09-16T10:30:00' },
    { nodeId: 'b', nodeLabel: 'Hotel', changeType: 'preserved', description: 'Unchanged.', newStart: '2025-09-12T13:00:00' },
    { nodeId: 'c', nodeLabel: 'Tour', changeType: 'rescheduled', description: 'Moved later.', newStart: null },
  ],
} as unknown as RecoveryOption;

describe('BeforeAfterView', () => {
  it('says which day a moved booking now falls on, since "departing 08:00" does not', () => {
    vi.mocked(AppContextModule.useApp).mockReturnValue({
      trip: { nodes: [] }, preDisruptionTrip: null, appliedRecovery: applied,
    } as unknown as ReturnType<typeof AppContextModule.useApp>);
    render(<BeforeAfterView />);
    expect(screen.getByText(/→ 16 Sept?,? 08:00|→ 16 Sep/)).toBeInTheDocument();
  });

  it('does not repeat the date for unchanged bookings or when none is known', () => {
    vi.mocked(AppContextModule.useApp).mockReturnValue({
      trip: { nodes: [] }, preDisruptionTrip: null, appliedRecovery: applied,
    } as unknown as ReturnType<typeof AppContextModule.useApp>);
    render(<BeforeAfterView />);
    expect(screen.getAllByText(/^→ /)).toHaveLength(1);
  });
});
