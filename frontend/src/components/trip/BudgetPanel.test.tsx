import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { BudgetPanel } from './BudgetPanel';
import * as api from '@/services/api';

vi.mock('@/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/services/api')>();
  return { ...actual, getBudgetPlan: vi.fn(), applyBudgetMove: vi.fn() };
});

const base: api.BudgetPlan = {
  tripId: 't1', budget: 50000, totalCost: 59300, gap: 9300, status: 'unachievable', projectedTotal: 56400, remainingGap: 6400,
  fixedCost: 56400, flexibleCost: 2900, estimatedCost: 59300, bookedCost: 0,
  categories: [{ category: 'flight', cost: 17000, share: 0.29 }, { category: 'activity', cost: 2900, share: 0.05 }],
  recommended: [{ nodeId: 'a1', kind: 'swap', title: 'Pangong Lake Kayaking', saving: 800, newTitle: 'Pangong Lake', newCost: 1000, tradeoff: "Replaces 'Pangong Lake Kayaking' with 'Pangong Lake' in the same time slot." }],
  options: [],
};

beforeEach(() => {
  // Block body on purpose: returning the mock would make vitest call it as a cleanup hook.
  vi.mocked(api.getBudgetPlan).mockReset();
  vi.mocked(api.applyBudgetMove).mockReset();
});

describe('BudgetPanel', () => {
  it('analyses the initial budget on mount and says plainly when the gap cannot be closed', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue(base);
    render(<BudgetPanel tripId="t1" initialBudget={50000} />);
    expect(await screen.findByText(/cannot be closed/i)).toBeInTheDocument();
    expect(api.getBudgetPlan).toHaveBeenCalledWith('t1', 50000);
    expect(screen.getByText(/still ₹6,400 over/i)).toBeInTheDocument();
    expect(screen.getByText('saves ₹800')).toBeInTheDocument();
    expect(screen.getByText(/nothing changes until you apply a saving and confirm it/i)).toBeInTheDocument();
  });

  it('shows spare money and no suggestions when within budget', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue({ ...base, budget: 70000, gap: -10700, status: 'within_budget', recommended: [], projectedTotal: 59300, remainingGap: 0 });
    render(<BudgetPanel tripId="t1" initialBudget={70000} />);
    expect(await screen.findByText('Within budget')).toBeInTheDocument();
    expect(screen.getByText('₹10,700 to spare')).toBeInTheDocument();
    expect(screen.queryByText(/saves ₹/)).not.toBeInTheDocument();
  });

  it('rejects an empty or non-positive budget without calling the API', async () => {
    render(<BudgetPanel tripId="t1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Check' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/greater than zero/i);
    expect(api.getBudgetPlan).not.toHaveBeenCalled();
  });

  it('runs a manual check and surfaces API errors', async () => {
    vi.mocked(api.getBudgetPlan).mockRejectedValue(new Error('Trip not found'));
    render(<BudgetPanel tripId="t1" />);
    fireEvent.change(screen.getByPlaceholderText('e.g. 50000'), { target: { value: '40000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Check' }));
    await waitFor(() => expect(api.getBudgetPlan).toHaveBeenCalledWith('t1', 40000));
    expect(await screen.findByRole('alert')).toHaveTextContent('Trip not found');
  });

  it('says how much of the total is an estimate and how much is a real booking', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue({ ...base, estimatedCost: 40000, bookedCost: 19300 });
    render(<BudgetPanel tripId="t1" initialBudget={50000} />);
    expect(await screen.findByText(/₹40,000 is a template estimate, not a live price/)).toBeInTheDocument();
    expect(screen.getByText(/₹19,300 comes from your own bookings/)).toBeInTheDocument();
  });

  it('omits the half of the split that is zero', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue({ ...base, estimatedCost: 0, bookedCost: 59300 });
    render(<BudgetPanel tripId="t1" initialBudget={50000} />);
    expect(await screen.findByText(/comes from your own bookings/)).toBeInTheDocument();
    expect(screen.queryByText(/template estimate/)).not.toBeInTheDocument();
  });

  it('never changes a booking on the first click: it asks, and Cancel backs out', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue(base);
    render(<BudgetPanel tripId="t1" initialBudget={50000} />);
    fireEvent.click(await screen.findByRole('button', { name: /Apply: swap Pangong Lake Kayaking for Pangong Lake/ }));
    expect(screen.getByText(/Swap to Pangong Lake\?/)).toBeInTheDocument();
    expect(screen.getByText(/This changes your itinerary/)).toBeInTheDocument();
    expect(api.applyBudgetMove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByText(/This changes your itinerary/)).not.toBeInTheDocument();
    expect(api.applyBudgetMove).not.toHaveBeenCalled();
  });

  it('applies the saving only after the explicit yes, then reloads and re-checks', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue(base);
    vi.mocked(api.applyBudgetMove).mockResolvedValue({ trip: {}, kind: 'swap', title: 'a', newTitle: 'b', saving: 800, totalCost: 58500 } as unknown as api.BudgetApplyResult);
    const onApplied = vi.fn();
    render(<BudgetPanel tripId="t1" initialBudget={50000} onApplied={onApplied} />);
    fireEvent.click(await screen.findByRole('button', { name: /Apply: swap/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, apply' }));
    await waitFor(() => expect(api.applyBudgetMove).toHaveBeenCalledWith('t1', { nodeId: 'a1', kind: 'swap', newTitle: 'Pangong Lake' }));
    await waitFor(() => expect(onApplied).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(api.getBudgetPlan).toHaveBeenCalledTimes(2)); // the initial check, then after applying
  });

  it('describes a removal as a removal', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue({
      ...base,
      recommended: [{ nodeId: 'a2', kind: 'drop', title: 'Alchi Monastery', saving: 500, newTitle: null, newCost: null, tradeoff: 'Removes it.' }],
    });
    render(<BudgetPanel tripId="t1" initialBudget={50000} />);
    fireEvent.click(await screen.findByRole('button', { name: /Apply: remove Alchi Monastery/ }));
    expect(screen.getByText(/Remove Alchi Monastery\?/)).toBeInTheDocument();
  });

  it('shows why a change was refused and does not report it as applied', async () => {
    vi.mocked(api.getBudgetPlan).mockResolvedValue(base);
    vi.mocked(api.applyBudgetMove).mockRejectedValue(new Error('Resolve the active disruption before changing the itinerary for a budget.'));
    const onApplied = vi.fn();
    render(<BudgetPanel tripId="t1" initialBudget={50000} onApplied={onApplied} />);
    fireEvent.click(await screen.findByRole('button', { name: /Apply: swap/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, apply' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/active disruption/);
    expect(onApplied).not.toHaveBeenCalled();
  });
});
