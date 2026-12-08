import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { useState } from 'react';
import { Sidebar } from './Sidebar';
import * as RouterModule from '@/lib/router';
import * as AppContextModule from '@/store/AppContext';

vi.mock('@/lib/router', () => ({ useRouter: vi.fn() }));
vi.mock('@/store/AppContext', () => ({ useApp: vi.fn() }));

beforeEach(() => {
  vi.mocked(RouterModule.useRouter).mockReturnValue({ route: 'dashboard', navigate: vi.fn() } as unknown as ReturnType<typeof RouterModule.useRouter>);
  vi.mocked(AppContextModule.useApp).mockReturnValue({ phase: 'idle', trip: { nodes: [] } } as unknown as ReturnType<typeof AppContextModule.useApp>);
});

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>More</button>
      <Sidebar mobileOpen={open} onCloseMobile={() => setOpen(false)} />
    </>
  );
}

describe('Sidebar phone menu keyboard behaviour', () => {
  it('moves focus inside when it opens, and closes on Escape returning focus to the opener', () => {
    render(<Harness />);
    const opener = screen.getByRole('button', { name: 'More' });
    opener.focus();
    fireEvent.click(opener);

    const dialog = screen.getByRole('dialog', { name: 'Navigation' });
    expect(dialog).toContainElement(document.activeElement as HTMLElement);

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it('keeps Tab and Shift+Tab inside the open menu', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'More' }));
    const dialog = screen.getByRole('dialog', { name: 'Navigation' });
    const focusable = within(dialog).getAllByRole('button');
    const first = focusable[0];
    const last = focusable[focusable.length - 1];

    last.focus();
    fireEvent.keyDown(window, { key: 'Tab' });
    expect(first).toHaveFocus();
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(last).toHaveFocus();
  });

  it('does nothing on Escape while the menu is closed', () => {
    render(<Harness />);
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
