import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MobileNav } from './MobileNav';
import * as RouterModule from '@/lib/router';

vi.mock('@/lib/router', () => ({ useRouter: vi.fn() }));

const navigate = vi.fn();
beforeEach(() => {
  navigate.mockClear();
  vi.mocked(RouterModule.useRouter).mockReturnValue({ route: 'dashboard', navigate } as unknown as ReturnType<typeof RouterModule.useRouter>);
});

describe('MobileNav', () => {
  it('offers four destinations plus More, each with a visible text label', () => {
    render(<MobileNav onOpenMenu={() => {}} />);
    const nav = screen.getByRole('navigation', { name: 'Primary (mobile)' });
    const labels = within(nav).getAllByRole('button').map((b) => b.textContent);
    expect(labels).toEqual(['Dashboard', 'Itinerary', 'Live Updates', 'AI Assistant', 'More']);
  });

  it('marks the current page for assistive tech, not just with colour', () => {
    render(<MobileNav onOpenMenu={() => {}} />);
    expect(screen.getByRole('button', { name: 'Dashboard' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: 'Itinerary' })).not.toHaveAttribute('aria-current');
  });

  it('navigates, and More opens the full navigation', () => {
    const onOpenMenu = vi.fn();
    render(<MobileNav onOpenMenu={onOpenMenu} />);
    fireEvent.click(screen.getByRole('button', { name: 'Live Updates' }));
    expect(navigate).toHaveBeenCalledWith('live');
    fireEvent.click(screen.getByRole('button', { name: 'More' }));
    expect(onOpenMenu).toHaveBeenCalledTimes(1);
  });

  it('is hidden from tablet width up, where the sidebar takes over', () => {
    render(<MobileNav onOpenMenu={() => {}} />);
    expect(screen.getByRole('navigation', { name: 'Primary (mobile)' })).toHaveClass('md:hidden');
  });
});
