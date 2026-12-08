/** The 3D scene is a ~870 KB chunk (235 KB gzipped): worth it on a laptop, not on a
 * phone or a metered connection. Phones, data-saver and 2G-class connections get
 * the static art instead, and the chunk is never fetched. `?hero=static` forces it. */
export function shouldUseWebgl(win: Window = window): boolean {
  if (new URLSearchParams(win.location.search).get('hero') === 'static') return false;
  if (typeof win.matchMedia === 'function' && win.matchMedia('(max-width: 767px)').matches) return false;
  const connection = (win.navigator as Navigator & { connection?: { saveData?: boolean; effectiveType?: string } }).connection;
  if (connection?.saveData || connection?.effectiveType === 'slow-2g' || connection?.effectiveType === '2g') return false;
  return true;
}
