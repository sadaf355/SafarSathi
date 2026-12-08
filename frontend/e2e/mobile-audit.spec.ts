import fs from 'node:fs';
import path from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import {
  inspectMobileLayout,
  openNavSection,
  resetLadakhTrip,
  stubExternalFonts,
  type MobileLayoutReport,
} from './helpers';

const shotDir = path.resolve(process.cwd(), 'test-results/mobile-audit');
const reportFile = path.join(shotDir, 'mobile-layout-report.json');

async function collectAxe(page: import('@playwright/test').Page, label: string) {
  await page.evaluate(async () => {
    const finite = document
      .getAnimations()
      .filter((a) => a.effect?.getTiming().iterations !== Infinity);
    await Promise.all(finite.map((a) => a.finished.catch(() => undefined)));
  });
  const results = await new AxeBuilder({ page }).analyze();
  return results.violations.map(
    (v) =>
      `[${label}] [${v.impact ?? 'unknown'}] ${v.id}: ${v.help} (${v.nodes.length} node(s): ${v.nodes
        .slice(0, 4)
        .map((n) => n.target.join(' '))
        .join(', ')})`,
  );
}

test.describe('Mobile 375x812 audit and screenshots', () => {
  test.beforeEach(async ({ request }) => {
    await resetLadakhTrip(request);
    fs.mkdirSync(shotDir, { recursive: true });
  });

  test('captures full-page screenshots and audits layout, axe, and touch targets at 375x812', async ({
    page,
  }) => {
    test.setTimeout(180_000);
    page.on('pageerror', (err) => console.error('PAGEERROR:', err.message));
    await stubExternalFonts(page);

    const reports: MobileLayoutReport[] = [];
    const axeViolations: string[] = [];

    // 1. Landing page
    await page.goto('/#/', { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: /Same Destinations/i, level: 1 })).toBeVisible({ timeout: 60_000 });
    axeViolations.push(...(await collectAxe(page, 'Landing page')));
    reports.push(await inspectMobileLayout(page, 'Landing page'));
    await page.screenshot({ path: path.join(shotDir, '01-landing.png'), fullPage: true });

    // 2. Enter Login via Get Started CTA & open Dashboard
    await page.getByRole('button', { name: /Get Started/i }).first().click();
    const demoBtn = page.getByRole('button', { name: /Continue as Demo Traveler/i });
    await expect(demoBtn).toBeVisible({ timeout: 45_000 });
    axeViolations.push(...(await collectAxe(page, 'Login screen')));
    await demoBtn.click();
    await expect(page.getByRole('heading', { name: /Good (Morning|Afternoon|Evening)/i })).toBeVisible({
      timeout: 60_000,
    });
    await expect(page.getByRole('button', { name: /View Details|Trip Summary/i }).first()).toBeVisible({
      timeout: 30_000,
    });
    axeViolations.push(...(await collectAxe(page, 'Dashboard')));
    reports.push(await inspectMobileLayout(page, 'Dashboard'));
    await page.screenshot({ path: path.join(shotDir, '02-dashboard.png'), fullPage: true });

    // 3. Trip graph (Dependencies tab)
    await openNavSection(page, /^My Bookings$/i);
    await expect(page.getByRole('heading', { name: 'My Bookings' })).toBeVisible();
    await page.locator('article', { hasText: '12 Sep' }).first().getByRole('button', { name: /View Details|Trip Summary/i }).click();
    await expect(page.getByRole('heading', { name: "Aisha's Ladakh Expedition" })).toBeVisible();
    await page.getByRole('tab', { name: 'Dependencies' }).click();
    await page.locator('.react-flow').first().waitFor({ state: 'visible', timeout: 15_000 }).catch(() => {});
    axeViolations.push(...(await collectAxe(page, 'Trip Graph')));
    reports.push(await inspectMobileLayout(page, 'Trip Graph'));
    await page.screenshot({ path: path.join(shotDir, '03-trip-graph.png'), fullPage: true });

    // 4. Trigger disruption & inspect Impact Analysis
    await openNavSection(page, /^Dashboard$/i);
    await page.getByRole('button', { name: /Simulate Delays/i }).click();
    const dialog = page.getByRole('dialog', { name: /Simulate a disruption/i });
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button', { name: /Flight delay/i }).click();
    await dialog.getByLabel(/Which booking\?/i).selectOption('bom-del');
    await expect(dialog.getByText(/node\(s\) affected/i)).toBeVisible();
    await dialog.getByRole('button', { name: /Confirm Disruption/i }).click();
    await expect(page.getByRole('heading', { name: /We found a safer way forward\./i })).toBeVisible();

    await openNavSection(page, /^My Bookings$/i);
    await page.locator('article', { hasText: '12 Sep' }).first().getByRole('button', { name: /View Details|Trip Summary/i }).click();
    await expect(page.getByRole('heading', { name: 'What this affects' })).toBeVisible();
    axeViolations.push(...(await collectAxe(page, 'Impact Analysis')));
    reports.push(await inspectMobileLayout(page, 'Impact Analysis'));
    await page.screenshot({ path: path.join(shotDir, '04-impact-analysis.png'), fullPage: true });

    // 5. Recovery options
    await page.getByRole('button', { name: /See recovery options/i }).click();
    await expect(page.getByRole('heading', { name: /We found a safer way forward\./i })).toBeVisible();
    axeViolations.push(...(await collectAxe(page, 'Recovery Options')));
    reports.push(await inspectMobileLayout(page, 'Recovery Options'));
    await page.screenshot({ path: path.join(shotDir, '05-recovery-options.png'), fullPage: true });

    fs.writeFileSync(reportFile, JSON.stringify({ axeViolations, reports }, null, 2));
    console.log('AXE VIOLATIONS:', JSON.stringify(axeViolations, null, 2));
    console.log('MOBILE LAYOUT REPORT:', JSON.stringify(reports, null, 2));

    expect(axeViolations, `Axe violations: ${axeViolations.join(' | ')}`).toEqual([]);
    for (const r of reports) {
      expect(r.horizontalOverflowPx, `Horizontal scroll on ${r.label} (scrollWidth=${r.scrollWidth}, innerWidth=${r.innerWidth})`).toBe(0);
      expect(r.overlappingTargets, `Overlapping targets on ${r.label}: ${JSON.stringify(r.overlappingTargets)}`).toEqual([]);
      expect(r.smallTouchTargets, `Touch targets <44px on ${r.label}: ${JSON.stringify(r.smallTouchTargets)}`).toEqual([]);
    }
  });
});
