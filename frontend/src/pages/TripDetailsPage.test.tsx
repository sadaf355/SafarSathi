import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { TripDetailsPage } from './TripDetailsPage';
import { ToastProvider } from '@/components/ui/ToastProvider';
import * as AppContextModule from '@/store/AppContext';
import * as icsModule from '@/lib/ics';
import type { Trip } from '@/types';

const navigate = vi.fn();
vi.mock('@/store/AppContext', () => ({ useApp: vi.fn() }));
vi.mock('@/lib/router', () => ({ useRouter: () => ({ navigate, route: 'trip', params: {}, consumeParams: vi.fn() }) }));
vi.mock('@/hooks/useTravelData', () => ({
  useJourney: () => ({ stops: [], legs: [], stays: [], activities: [] }),
  useStopWeather: () => [],
}));
vi.mock('@/components/layout/ShellActions', () => ({
  useShellActions: () => ({ openAddBooking: vi.fn(), openSimulate: vi.fn(), openSupport: vi.fn(), openCreateTrip: vi.fn() }),
}));
vi.mock('@/components/layout/PageContext', () => ({
  ActiveTripBadge: () => null,
  Breadcrumbs: () => null,
}));
vi.mock('@/components/travel/JourneyRoute', () => ({ JourneyRoute: () => <div /> }));

const sampleTrip: Trip = {
  id: 'trip-ladakh-2025',
  name: "Aisha's Ladakh Expedition",
  travelerName: 'Aisha Khan',
  route: 'Mumbai → Delhi → Leh',
  origin: 'Mumbai',
  destination: 'Leh',
  startDate: '12 Sep 2025',
  endDate: '16 Sep 2025',
  nodes: [
    {
      id: 'del-leh',
      category: 'flight',
      label: 'DEL → IXL',
      title: 'Delhi → Leh',
      subtitle: 'Go First G8-208',
      location: 'Delhi (DEL)',
      scheduledTime: '12 Sep · 13:30–14:45',
      provider: 'Go First',
      confirmation: 'G8-208',
      cost: 9200,
      cancellationPolicy: 'Non-refundable',
      refundable: false,
      riskLevel: 10,
      dependencyCount: 2,
      status: 'recovered',
      day: 1,
      icon: 'plane',
      scheduledStart: '2025-09-12T10:15:00',
      scheduledEnd: '2025-09-12T11:30:00',
      actualStart: '2025-09-12T13:30:00',
      actualEnd: '2025-09-12T14:45:00',
    },
  ],
  edges: [],
  tripValue: 9200,
  healthScore: 87,
  status: 'recovered',
  days: [],
};

describe('TripDetailsPage calendar export', () => {
  beforeEach(() => {
    vi.mocked(AppContextModule.useApp).mockReturnValue({
      trip: sampleTrip,
      phase: 'recovered',
      deleteNode: vi.fn(),
      activeDisruption: null,
    } as unknown as ReturnType<typeof AppContextModule.useApp>);
  });

  it('downloads an .ics file when "Export to calendar" is clicked', () => {
    const spy = vi.spyOn(icsModule, 'downloadTripIcs').mockReturnValue('aisha-s-ladakh-expedition.ics');
    render(
      <ToastProvider>
        <TripDetailsPage />
      </ToastProvider>
    );

    const btn = screen.getByRole('button', { name: /Export to calendar/i });
    expect(btn).toBeEnabled();
    fireEvent.click(btn);

    expect(spy).toHaveBeenCalledWith(sampleTrip);
    expect(screen.getByText('Calendar exported')).toBeInTheDocument();
    spy.mockRestore();
  });
});
