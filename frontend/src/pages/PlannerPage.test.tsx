import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { PlannerPage } from './PlannerPage';
import { ToastProvider } from '@/components/ui/ToastProvider';
import * as AppContextModule from '@/store/AppContext';
import * as api from '@/services/api';

const navigate = vi.fn();
vi.mock('@/store/AppContext', () => ({ useApp: vi.fn() }));
vi.mock('@/lib/router', () => ({ useRouter: () => ({ navigate, route: 'planner', params: {}, consumeParams: vi.fn() }) }));
vi.mock('@/components/layout/PageHero', () => ({ PageHero: ({ title }: { title: string }) => <h1>{title}</h1> }));
vi.mock('@/components/trip/BudgetPanel', () => ({
  BudgetPanel: ({ tripId, initialBudget }: { tripId: string; initialBudget?: number | null }) => <div data-testid="budget" data-trip={tripId} data-budget={initialBudget ?? ''} />,
}));
vi.mock('@/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/services/api')>();
  return { ...actual, getPlannerOptions: vi.fn(), generatePlan: vi.fn() };
});

const switchTrip = vi.fn();
const planned = {
  trip: { id: 'trip-new', name: 'Adventure week', route: 'Delhi → Leh', startDate: '12 Jun 2026', endDate: '17 Jun 2026' },
  personalizedNodeIds: ['n1'],
  planningTrace: ['Traveler interests: Adventure', "Day 4: matched 'Adventure' - swapped 'Pangong Lake' for 'Pangong Lake Kayaking'"],
  estimatedCost: 59300,
  budget: 50000,
  withinBudget: false,
  days: 6,
  origin: 'Delhi',
  costNote: 'x',
} as unknown as api.PlannedTrip;

beforeEach(() => {
  vi.mocked(AppContextModule.useApp).mockReturnValue({ trip: { id: 'seed-trip' }, switchTrip } as unknown as ReturnType<typeof AppContextModule.useApp>);
  vi.mocked(api.getPlannerOptions).mockResolvedValue({
    destinations: [
      { key: 'ladakh', name: 'Ladakh', origin: 'Delhi', origins: [{ city: 'Delhi', code: 'DEL', default: true }], lengthDays: 6, minDays: 5, costNote: 'Template estimates, not live prices; nothing is a booking.' },
      { key: 'goa', name: 'Goa', origin: 'Mumbai', origins: [{ city: 'Mumbai', code: 'BOM', default: true }, { city: 'Delhi', code: 'DEL', default: false }], lengthDays: 4, minDays: 3, costNote: 'Goa estimates, not live prices.' },
    ],
    interests: ['Adventure', 'Food'],
  });
  vi.mocked(api.generatePlan).mockReset();
  switchTrip.mockClear();
  navigate.mockClear();
});

const renderPage = () => render(<ToastProvider><PlannerPage /></ToastProvider>);

describe('PlannerPage', () => {
  it('loads destinations and interests from the backend and checks the active trip budget', async () => {
    renderPage();
    expect(await screen.findByRole('option', { name: 'Ladakh' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Adventure' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByText(/Template estimates, not live prices/i)).toBeInTheDocument();
    expect(screen.getByTestId('budget')).toHaveAttribute('data-trip', 'seed-trip');
  });

  it('sends the chosen interests and budget, switches to the new trip and explains the plan', async () => {
    vi.mocked(api.generatePlan).mockResolvedValue(planned);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Adventure' }));
    expect(screen.getByRole('button', { name: 'Adventure' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.change(screen.getByPlaceholderText('e.g. 50000'), { target: { value: '50000' } });
    fireEvent.click(screen.getByRole('button', { name: /Plan my trip/ }));

    await waitFor(() => expect(api.generatePlan).toHaveBeenCalledTimes(1));
    const req = vi.mocked(api.generatePlan).mock.calls[0][0];
    expect(req).toMatchObject({ destination: 'ladakh', budget: 50000, interests: ['Adventure'], origin: 'DEL', days: 6 });
    expect(req.startDate).toMatch(/^\d{4}-\d{2}-\d{2}$/);

    expect(await screen.findByText('Why this plan')).toBeInTheDocument();
    expect(screen.getByText(/swapped 'Pangong Lake' for 'Pangong Lake Kayaking'/)).toBeInTheDocument();
    expect(switchTrip).toHaveBeenCalledWith('trip-new');
    const budget = screen.getByTestId('budget');
    expect(budget).toHaveAttribute('data-trip', 'trip-new');
    expect(budget).toHaveAttribute('data-budget', '50000');
  });

  it('shows the backend error and does not switch trips when planning fails', async () => {
    vi.mocked(api.generatePlan).mockRejectedValue(new Error("No planner template for 'Atlantis' yet."));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Plan my trip/ }));
    expect(await screen.findByText(/No planner template/)).toBeInTheDocument();
    expect(switchTrip).not.toHaveBeenCalled();
  });

  it('reports a planner-options failure instead of rendering a dead form', async () => {
    vi.mocked(api.getPlannerOptions).mockRejectedValue(new Error('offline'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('offline');
  });

  it('offers each destination its own origins and lengths, and sends the choice', async () => {
    vi.mocked(api.generatePlan).mockResolvedValue(planned);
    renderPage();
    fireEvent.change(await screen.findByLabelText('Destination'), { target: { value: 'goa' } });

    const origin = screen.getByLabelText('Starting from') as HTMLSelectElement;
    expect(Array.from(origin.options).map((o) => o.value)).toEqual(['BOM', 'DEL']);
    const length = screen.getByLabelText('Trip length') as HTMLSelectElement;
    expect(Array.from(length.options).map((o) => o.value)).toEqual(['3', '4']);
    expect(length.value).toBe('4');

    fireEvent.change(origin, { target: { value: 'DEL' } });
    fireEvent.change(length, { target: { value: '3' } });
    fireEvent.click(screen.getByRole('button', { name: /Plan my trip/ }));
    await waitFor(() => expect(api.generatePlan).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.generatePlan).mock.calls[0][0]).toMatchObject({ destination: 'goa', origin: 'DEL', days: 3 });
  });

  it("falls back to the new destination's defaults so the form never holds a combination it cannot plan", async () => {
    renderPage();
    const destination = await screen.findByLabelText('Destination');
    fireEvent.change(destination, { target: { value: 'goa' } });
    fireEvent.change(screen.getByLabelText('Starting from'), { target: { value: 'DEL' } });
    fireEvent.change(screen.getByLabelText('Trip length'), { target: { value: '3' } });

    fireEvent.change(destination, { target: { value: 'ladakh' } });
    expect((screen.getByLabelText('Starting from') as HTMLSelectElement).value).toBe('DEL');
    expect((screen.getByLabelText('Trip length') as HTMLSelectElement).value).toBe('6');
    expect(screen.getByText(/Template estimates, not live prices/i)).toBeInTheDocument();
  });

  it('shows the planned trip length in the result', async () => {
    vi.mocked(api.generatePlan).mockResolvedValue(planned);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Plan my trip/ }));
    expect(await screen.findByText(/6 days/)).toBeInTheDocument();
  });
});
