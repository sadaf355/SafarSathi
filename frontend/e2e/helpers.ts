import AxeBuilder from '@axe-core/playwright';
import { expect, type APIRequestContext, type Page } from '@playwright/test';

const backendPort = Number(process.env.PLAYWRIGHT_BACKEND_PORT || 8009);
export const BACKEND_URL = `http://127.0.0.1:${backendPort}`;
export const LADAKH_TRIP_ID = 'trip-ladakh-2025';

export async function resetLadakhTrip(request: APIRequestContext): Promise<void> {
  const resp = await request.post(`${BACKEND_URL}/api/trips/${LADAKH_TRIP_ID}/reset`);
  expect(resp.ok()).toBeTruthy();
}

export async function expectNoBrokenBookings(request: APIRequestContext): Promise<void> {
  const resp = await request.get(`${BACKEND_URL}/api/trips/${LADAKH_TRIP_ID}`);
  expect(resp.ok()).toBeTruthy();
  const trip = (await resp.json()) as {
    status: string;
    nodes: Array<{ id: string; title: string; status: string }>;
  };
  const problematic = trip.nodes.filter((n) =>
    ['broken', 'cancelled', 'at-risk'].includes(n.status)
  );
  expect(problematic, 'Expected zero broken/cancelled/at-risk bookings in Ladakh trip').toEqual([]);
}

export async function auditAxe(page: Page, pageLabel: string): Promise<void> {
  // Wait for finite entry/reveal CSS animations (e.g. staggered animate-fade-in)
  // to finish so axe measures final opacity rather than mid-fade contrast.
  await page.evaluate(async () => {
    const finite = document
      .getAnimations()
      .filter((a) => a.effect?.getTiming().iterations !== Infinity);
    await Promise.all(finite.map((a) => a.finished.catch(() => undefined)));
  });
  const results = await new AxeBuilder({ page }).analyze();
  const formatted = results.violations.map(
    (v) =>
      `[${v.impact ?? 'unknown'}] ${v.id}: ${v.help} (${v.nodes.length} node(s): ${v.nodes
        .slice(0, 5)
        .map((n) => `${n.target.join(' ')} :: ${n.failureSummary ?? ''}`)
        .join(' ; ')})`
  );
  if (formatted.length > 0) {
    console.error(`Axe violations on ${pageLabel}:\n${formatted.join('\n')}`);
  }
  expect(results.violations, `Axe violations on ${pageLabel}: ${formatted.join(' | ')}`).toEqual([]);
}

export async function stubExternalFonts(page: Page): Promise<void> {
  await page.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, (route) =>
    route.fulfill({ status: 200, contentType: 'text/css', body: '' }),
  );
}

export async function signInAsDemoTraveler(page: Page): Promise<void> {
  await stubExternalFonts(page);
  await page.goto('/#/login');
  await expect(page.getByRole('button', { name: /Continue as Demo Traveler/i })).toBeVisible();
  await auditAxe(page, 'Login screen');

  await page.getByRole('button', { name: /Continue as Demo Traveler/i }).click();
  await expect(page.getByRole('heading', { name: /Good (Morning|Afternoon|Evening)/i })).toBeVisible({
    timeout: 60_000,
  });
  await auditAxe(page, 'Dashboard');
}

export async function openNavSection(page: Page, sectionName: RegExp): Promise<void> {
  const direct = page.getByRole('button', { name: sectionName }).first();
  if (await direct.isVisible().catch(() => false)) {
    await direct.click();
    return;
  }
  const menuBtn = page.getByRole('button', { name: /^Open navigation$/i });
  await expect(menuBtn).toBeVisible();
  await menuBtn.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: sectionName }).first().click();
}

export interface MobileLayoutReport {
  label: string;
  innerWidth: number;
  scrollWidth: number;
  horizontalOverflowPx: number;
  overflowingElements: Array<{ tag: string; text: string; right: number; left: number }>;
  clippedElements: Array<{ tag: string; text: string; scrollWidth: number; clientWidth: number }>;
  overlappingTargets: Array<{ a: string; b: string }>;
  smallTouchTargets: Array<{ tag: string; label: string; width: number; height: number }>;
}

export async function inspectMobileLayout(page: Page, label: string): Promise<MobileLayoutReport> {
  return page.evaluate((pageLabel) => {
    const vw = window.innerWidth;
    const sw = document.documentElement.scrollWidth;
    const isVisible = (el: Element): boolean => {
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0.5 && r.height > 0.5;
    };
    const describe = (el: Element): string => {
      const aria = el.getAttribute('aria-label') || el.getAttribute('title') || '';
      const txt = (el.textContent || '').replace(/\s+/g, ' ').trim();
      return (aria || txt || el.tagName).slice(0, 60);
    };

    const overflowingElements: MobileLayoutReport['overflowingElements'] = [];
    const clippedElements: MobileLayoutReport['clippedElements'] = [];

    for (const el of Array.from(document.querySelectorAll('*'))) {
      if (!isVisible(el)) continue;
      if (el.classList.contains('sr-only') || el.closest('.sr-only, .react-flow__viewport, .leaflet-container, svg, canvas')) continue;
      const style = window.getComputedStyle(el);
      const r = el.getBoundingClientRect();
      // Ignore fixed full-bleed decorative layers
      if (r.right > vw + 2 && style.overflowX !== 'auto' && style.overflowX !== 'scroll') {
        overflowingElements.push({
          tag: el.tagName.toLowerCase(),
          text: describe(el),
          right: Math.round(r.right),
          left: Math.round(r.left),
        });
      }
      if (
        (style.overflowX === 'hidden' || style.textOverflow === 'ellipsis') &&
        el.clientWidth > 0 &&
        el.scrollWidth > el.clientWidth + 2 &&
        !el.classList.contains('react-flow') &&
        !el.closest('.react-flow')
      ) {
        clippedElements.push({
          tag: el.tagName.toLowerCase(),
          text: describe(el),
          scrollWidth: el.scrollWidth,
          clientWidth: el.clientWidth,
        });
      }
    }

    const interactiveSelector =
      'button, a[href], input:not([type="hidden"]), select, textarea, [role="button"], [role="tab"], [role="menuitem"], [role="slider"]';
    const interactiveEls = Array.from(document.querySelectorAll(interactiveSelector)).filter((el) => {
      if (!isVisible(el)) return false;
      if (el.classList.contains('sr-only') || el.closest('.sr-only, .react-flow__viewport, .leaflet-control-container, .leaflet-marker-pane')) return false;
      return true;
    });

    const smallTouchTargets: MobileLayoutReport['smallTouchTargets'] = [];
    const rects = interactiveEls.map((el) => ({ el, r: el.getBoundingClientRect(), label: describe(el) }));
    for (const item of rects) {
      const w = Math.round(item.r.width);
      const h = Math.round(item.r.height);
      if (w < 44 || h < 44) {
        smallTouchTargets.push({
          tag: item.el.tagName.toLowerCase(),
          label: item.label,
          width: w,
          height: h,
        });
      }
    }

    const overlappingTargets: MobileLayoutReport['overlappingTargets'] = [];
    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) {
        const A = rects[i];
        const B = rects[j];
        if (A.el.contains(B.el) || B.el.contains(A.el)) continue;
        // Skip fixed MobileNav bar vs underlying page content behind it (unless both are fixed/header nav items)
        const aFixed = !!A.el.closest('nav[aria-label="Primary (mobile)"]');
        const bFixed = !!B.el.closest('nav[aria-label="Primary (mobile)"]');
        if (aFixed !== bFixed) continue;
        const ix = Math.max(0, Math.min(A.r.right, B.r.right) - Math.max(A.r.left, B.r.left));
        const iy = Math.max(0, Math.min(A.r.bottom, B.r.bottom) - Math.max(A.r.top, B.r.top));
        if (ix > 4 && iy > 4) {
          overlappingTargets.push({ a: A.label, b: B.label });
        }
      }
    }

    return {
      label: pageLabel,
      innerWidth: vw,
      scrollWidth: sw,
      horizontalOverflowPx: Math.max(0, sw - vw),
      overflowingElements: overflowingElements.slice(0, 15),
      clippedElements: clippedElements.slice(0, 15),
      overlappingTargets: overlappingTargets.slice(0, 15),
      smallTouchTargets,
    };
  }, label);
}
