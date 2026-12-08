import { useEffect, useId, useRef, type RefObject } from 'react';
import { FOCUSABLE_SELECTOR, isTopLayer, popLayer, pushLayer } from '@/lib/layers';

/** The keyboard contract for anything that presents itself as a modal overlay:
 * focus moves inside when it opens, Tab and Shift+Tab stay inside, Escape closes it
 * (only if it is the topmost overlay), and focus returns to what opened it.
 * Modal and Drawer implement the same contract inline; this is for overlays with
 * their own markup, such as the phone navigation menu. */
export function useOverlayKeyboard(open: boolean, onClose: () => void, panelRef: RefObject<HTMLElement>): void {
  const id = useId();
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    if (!open) return;
    pushLayer(id);
    const opener = document.activeElement as HTMLElement | null;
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
      opener?.focus();
    };
  }, [open, id, panelRef]);
}
