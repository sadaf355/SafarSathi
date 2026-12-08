import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { Drawer } from './Drawer';
import { Modal } from './Modal';

describe('Drawer', () => {
  it('renders nothing while closed', () => {
    render(<Drawer open={false} onClose={() => {}} title="Booking"><p>details</p></Drawer>);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('is a labelled dialog and moves focus inside', () => {
    render(<Drawer open onClose={() => {}} title="Grand Dragon" subtitle="Hotel · Leh"><button>Ask AI</button></Drawer>);
    const dialog = screen.getByRole('dialog', { name: 'Grand Dragon' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveAccessibleDescription('Hotel · Leh');
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
  });

  it('closes from the close button, the backdrop and Escape', () => {
    const onClose = vi.fn();
    const { container } = render(<Drawer open onClose={onClose} title="B"><p>x</p></Drawer>);
    fireEvent.click(screen.getByRole('button', { name: 'Close details' }));
    fireEvent.keyDown(window, { key: 'Escape' });
    fireEvent.click(document.body.querySelector('[aria-hidden="true"].absolute') as HTMLElement);
    expect(onClose).toHaveBeenCalledTimes(3);
    expect(container).toBeEmptyDOMElement(); // portalled
  });

  it('keeps Tab inside the drawer in both directions', () => {
    render(<Drawer open onClose={() => {}} title="B"><button>First</button><button>Last</button></Drawer>);
    const close = screen.getByRole('button', { name: 'Close details' });
    const last = screen.getByRole('button', { name: 'Last' });
    last.focus();
    fireEvent.keyDown(window, { key: 'Tab' });
    expect(close).toHaveFocus();
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(last).toHaveFocus();
  });

  it('gives focus back to what opened it', () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return (<><button onClick={() => setOpen(true)}>Open</button><Drawer open={open} onClose={() => setOpen(false)} title="B"><p>x</p></Drawer></>);
    }
    render(<Harness />);
    const opener = screen.getByRole('button', { name: 'Open' });
    opener.focus();
    fireEvent.click(opener);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close details' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it('Escape closes only the topmost layer: a confirmation over a drawer leaves the drawer open', () => {
    const closeDrawer = vi.fn();
    const closeModal = vi.fn();
    render(
      <>
        <Drawer open onClose={closeDrawer} title="Booking"><button>Remove</button></Drawer>
        <Modal open onClose={closeModal} title="Remove this booking?"><button>Confirm</button></Modal>
      </>,
    );
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(closeModal).toHaveBeenCalledTimes(1);
    expect(closeDrawer).not.toHaveBeenCalled();
  });
});
