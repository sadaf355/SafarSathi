import { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { FOCUSABLE_SELECTOR, isTopLayer, popLayer, pushLayer } from '@/lib/layers';

interface DrawerProps {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  className?: string;
}

/** A side sheet for INFORMATION about something on the page (a booking's details).
 * Use a Modal only for a decision; a drawer keeps the page in view behind it.
 * Same keyboard contract as Modal: focus moves in, Tab stays inside, Escape closes
 * only the topmost layer, focus returns to what opened it. */
export function Drawer({ open, onClose, title, subtitle, children, className }: DrawerProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const previouslyFocused = useRef<HTMLElement | null>(null);
  const id = useId();
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    if (!open) return;
    pushLayer(id);
    previouslyFocused.current = document.activeElement as HTMLElement | null;
    const panel = panelRef.current;
    (panel?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR) ?? panel)?.focus();

    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (isTopLayer(id)) onCloseRef.current();
        return;
      }
      if (e.key !== 'Tab' || !panel) return;
      const focusable = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener('keydown', handler);
    return () => {
      window.removeEventListener('keydown', handler);
      popLayer(id);
      previouslyFocused.current?.focus();
    };
  }, [open, id]);

  if (!open) return null;

  return createPortal(
    <div className="fixed inset-0 z-[100] flex justify-end">
      <div className="absolute inset-0 bg-ink/30 animate-fade-in" onClick={onClose} aria-hidden="true" />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        aria-describedby={subtitle ? `${id}-subtitle` : undefined}
        tabIndex={-1}
        className={cn(
          'relative z-10 flex h-full w-full max-w-md flex-col border-l border-line bg-white shadow-lift outline-none animate-fade-in',
          className,
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-4 border-b border-line p-5">
          <div className="min-w-0">
            <h2 id={`${id}-title`} className="font-display text-lg font-bold text-ink">{title}</h2>
            {subtitle && <p id={`${id}-subtitle`} className="mt-1 text-sm text-ink-muted">{subtitle}</p>}
          </div>
          <button onClick={onClose} className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-ink-muted transition hover:bg-canvas hover:text-ink" aria-label="Close details">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-5 scrollbar-thin">{children}</div>
      </div>
    </div>,
    document.body,
  );
}
