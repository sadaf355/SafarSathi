import { expect, test } from '@playwright/test';
import { auditAxe, expectNoBrokenBookings, openNavSection, resetLadakhTrip, signInAsDemoTraveler } from './helpers';

test.describe('Demo flow', () => {
  test.beforeEach(async ({ request }) => {
    await resetLadakhTrip(request);
  });

  test('Demo traveler triggers a flight delay on Ladakh, inspects impact, and applies top recovery plan', async ({
    page,
    request,
  }) => {
    await signInAsDemoTraveler(page);

    // Open My Bookings and open the Ladakh trip
    await openNavSection(page, /^My Bookings$/i);
    await expect(page.getByRole('heading', { name: 'My Bookings' })).toBeVisible();
    const ladakhCard = page.locator('article', { hasText: '12 Sep' }).first();
    await expect(ladakhCard).toBeVisible();
    await auditAxe(page, 'My Bookings');

    await ladakhCard.getByRole('button', { name: /View Details|Trip Summary/i }).click();
    await expect(page.getByRole('heading', { name: "Aisha's Ladakh Expedition" })).toBeVisible();
    await auditAxe(page, 'Ladakh Trip Details (Timeline)');

    // Trigger a flight delay via Dashboard Quick Actions
    await openNavSection(page, /^Dashboard$/i);
    await page.getByRole('button', { name: /Simulate Delays/i }).click();
    const simulateDialog = page.getByRole('dialog', { name: /Simulate a disruption/i });
    await expect(simulateDialog).toBeVisible();

    await simulateDialog.getByRole('button', { name: /Flight delay/i }).click();
    await simulateDialog.getByLabel(/Which booking\?/i).selectOption('bom-del');
    await expect(simulateDialog.getByText(/node\(s\) affected/i)).toBeVisible();
    await auditAxe(page, 'Simulate Disruption Modal');

    await simulateDialog.getByRole('button', { name: /Confirm Disruption/i }).click();

    // Wait for cascade and Recovery options to be ready
    await expect(page.getByRole('heading', { name: /We found a safer way forward\./i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Apply Recovery & Re-Validate/i })).toBeEnabled();

    // Visit Trip Details Impact Analysis and verify affected bookings are shown
    await openNavSection(page, /^My Bookings$/i);
    await page.locator('article', { hasText: '12 Sep' }).first().getByRole('button', { name: /View Details|Trip Summary/i }).click();
    await expect(page.getByRole('tab', { name: 'Impact', selected: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'What this affects' })).toBeVisible();
    await expect(page.getByText(/Downstream impact/i)).toBeVisible();
    await expect(page.getByText(/Delhi → Leh/i).first()).toBeVisible();
    await auditAxe(page, 'Trip Details (Impact Analysis)');

    // Open Recovery from Impact Analysis
    await page.getByRole('button', { name: /See recovery options/i }).click();
    await expect(page.getByRole('heading', { name: /We found a safer way forward\./i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Apply Recovery & Re-Validate/i })).toBeEnabled();
    await auditAxe(page, 'Recovery Page');

    // Open confirmation dialog and apply top recovery plan
    await page.getByRole('button', { name: /Apply Recovery & Re-Validate/i }).click();
    const confirmDialog = page.getByRole('dialog', { name: /Apply this recovery\?/i });
    await expect(confirmDialog).toBeVisible();
    await auditAxe(page, 'Recovery Confirmation Dialog');

    await confirmDialog.getByRole('button', { name: /Confirm & Re-Validate/i }).click();

    // Assert recovery completed
    await expect(page.getByRole('heading', { name: /Your journey is back on track\./i })).toBeVisible();
    await auditAxe(page, 'Recovery Page (Recovered)');

    // Inspect updated itinerary and assert no booking is left broken
    await page.getByRole('button', { name: /View updated itinerary/i }).click();
    await expect(page.getByRole('heading', { name: "Aisha's Ladakh Expedition" })).toBeVisible();
    await expect(page.getByText('Broken', { exact: true })).toHaveCount(0);
    await expect(page.getByText('Cancelled', { exact: true })).toHaveCount(0);
    await expectNoBrokenBookings(request);
    await auditAxe(page, 'Trip Details (After Recovery)');
  });
});
