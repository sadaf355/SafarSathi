import { expect, test } from '@playwright/test';
import { auditAxe, expectNoBrokenBookings, resetLadakhTrip, signInAsDemoTraveler } from './helpers';

test.describe('Stacked disruptions flow', () => {
  test.beforeEach(async ({ request }) => {
    await resetLadakhTrip(request);
  });

  test('Triggers a second disruption on an unresolved first one and recovers both in order', async ({
    page,
    request,
  }) => {
    await signInAsDemoTraveler(page);

    // Ensure Ladakh is the current trip on Dashboard
    await page.getByRole('button', { name: /^My Bookings$/i }).click();
    const ladakhCard = page.locator('article', { hasText: '12 Sep' }).first();
    await expect(ladakhCard).toBeVisible();
    await ladakhCard.getByRole('button', { name: /View Details|Trip Summary/i }).click();
    await expect(page.getByRole('heading', { name: "Aisha's Ladakh Expedition" })).toBeVisible();

    // 1. Trigger first disruption: Flight delay on Mumbai -> Delhi
    await page.getByRole('button', { name: /^Dashboard$/i }).first().click();
    await page.getByRole('button', { name: /Simulate Delays/i }).click();
    let simulateDialog = page.getByRole('dialog', { name: /Simulate a disruption/i });
    await expect(simulateDialog).toBeVisible();
    await simulateDialog.getByRole('button', { name: /Flight delay/i }).click();
    await simulateDialog.getByLabel(/Which booking\?/i).selectOption('bom-del');
    await simulateDialog.getByRole('button', { name: /Confirm Disruption/i }).click();

    await expect(page.getByRole('heading', { name: /We found a safer way forward\./i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Apply Recovery & Re-Validate/i })).toBeEnabled();

    // 2. While first disruption is unresolved, trigger a second stacked disruption on return flight
    await page.getByRole('button', { name: /Back to Dashboard/i }).click();
    await page.getByRole('button', { name: /Simulate Delays/i }).click();
    simulateDialog = page.getByRole('dialog', { name: /Simulate a disruption/i });
    await expect(simulateDialog).toBeVisible();

    await simulateDialog.getByRole('button', { name: /Flight cancellation/i }).click();
    await simulateDialog.getByLabel(/Which booking\?/i).selectOption('leh-return');

    const stackCheckbox = simulateDialog.getByLabel(/Add to the active disruption/i);
    await expect(stackCheckbox).toBeVisible();
    await expect(stackCheckbox).toBeChecked();
    await expect(simulateDialog.getByText(/node\(s\) affected/i)).toBeVisible();
    await auditAxe(page, 'Simulate Stacked Disruption Modal');

    await simulateDialog.getByRole('button', { name: /Confirm Disruption/i }).click();

    // Recovery page opens for the earliest disruption in the stack
    await expect(page.getByRole('heading', { name: /We found a safer way forward\./i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Apply Recovery & Re-Validate/i })).toBeEnabled();
    await auditAxe(page, 'Recovery Page (Stacked 1st Active)');

    // 3. Apply recovery for the first disruption
    await page.getByRole('button', { name: /Apply Recovery & Re-Validate/i }).click();
    let confirmDialog = page.getByRole('dialog', { name: /Apply this recovery\?/i });
    await expect(confirmDialog).toBeVisible();
    await confirmDialog.getByRole('button', { name: /Confirm & Re-Validate/i }).click();

    // Second disruption must now move to the front rather than declaring the trip recovered
    await expect(page.getByText(/Flight cancellation: Leh → Delhi → Mumbai/i)).toBeVisible();
    await expect(page.getByRole('button', { name: /Apply Recovery & Re-Validate/i })).toBeEnabled();
    await expect(page.getByRole('heading', { name: /Your journey is back on track\./i })).toHaveCount(0);
    await auditAxe(page, 'Recovery Page (Stacked 2nd Active)');

    // 4. Apply recovery for the second disruption
    await page.getByRole('button', { name: /Apply Recovery & Re-Validate/i }).click();
    confirmDialog = page.getByRole('dialog', { name: /Apply this recovery\?/i });
    await expect(confirmDialog).toBeVisible();
    await confirmDialog.getByRole('button', { name: /Confirm & Re-Validate/i }).click();

    // Now the full trip should be recovered with zero broken bookings
    await expect(page.getByRole('heading', { name: /Your journey is back on track\./i })).toBeVisible();
    await page.getByRole('button', { name: /View updated itinerary/i }).click();
    await expect(page.getByText('Broken', { exact: true })).toHaveCount(0);
    await expect(page.getByText('Cancelled', { exact: true })).toHaveCount(0);
    await expectNoBrokenBookings(request);
    await auditAxe(page, 'Trip Details (After Stacked Recovery)');
  });
});
