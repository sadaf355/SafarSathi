/** Shared by every overlay (Modal, Drawer) so they behave as one stack: only the
 * topmost reacts to Escape, so a confirmation opened over a drawer closes on its
 * own and leaves the drawer open. */

export const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

const openLayers: string[] = [];

export function pushLayer(id: string): void {
  openLayers.push(id);
}

export function popLayer(id: string): void {
  const index = openLayers.lastIndexOf(id);
  if (index !== -1) openLayers.splice(index, 1);
}

export function isTopLayer(id: string): boolean {
  return openLayers[openLayers.length - 1] === id;
}
