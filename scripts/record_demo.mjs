// Run: node scripts/record_demo.mjs (starts local backend + frontend and records demo/demo.webm at 1280x720)
import { createRequire } from 'node:module';
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');
const backendDir = path.join(repoRoot, 'backend');
const frontendDir = path.join(repoRoot, 'frontend');
const demoDir = path.join(repoRoot, 'demo');
const tempVideoDir = path.join(os.tmpdir(), 'safarsathi-demo-video');

const require = createRequire(import.meta.url);
const { chromium } = require(path.join(frontendDir, 'node_modules', 'playwright'));

const backendPort = 8010;
const frontendPort = 5180;
const backendUrl = `http://127.0.0.1:${backendPort}`;
const frontendUrl = `http://127.0.0.1:${frontendPort}`;
const pythonBin =
  [path.join(backendDir, '.venv', 'Scripts', 'python.exe'), path.join(backendDir, '.venv', 'bin', 'python')].find(
    (p) => fs.existsSync(p),
  ) || 'python';

fs.mkdirSync(demoDir, { recursive: true });
fs.rmSync(tempVideoDir, { recursive: true, force: true });
fs.mkdirSync(tempVideoDir, { recursive: true });

// Remove stale demo db so seeded demo data starts fresh
const demoDbPath = path.join(backendDir, 'demo_record.db');
for (const ext of ['', '-wal', '-shm']) {
  fs.rmSync(`${demoDbPath}${ext}`, { force: true });
}

async function waitForHttp(url, timeoutMs = 60_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const resp = await fetch(url);
      if (resp.ok || resp.status < 500) {
        return;
      }
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

function startServer(cmd, args, cwd, envOverrides) {
  const child = spawn(cmd, args, {
    cwd,
    env: { ...process.env, ...envOverrides },
    stdio: ['ignore', 'pipe', 'pipe'],
    shell: process.platform === 'win32' && cmd.endsWith('.cmd'),
  });
  child.stdout.on('data', (chunk) => {
    if (process.env.DEBUG_SERVERS) process.stdout.write(chunk);
  });
  child.stderr.on('data', (chunk) => {
    if (process.env.DEBUG_SERVERS) process.stderr.write(chunk);
  });
  return child;
}

const backendProc = startServer(
  pythonBin,
  ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(backendPort), '--timeout-graceful-shutdown', '1'],
  backendDir,
  {
    ENVIRONMENT: 'development',
    SEED_DEMO_DATA: 'true',
    REQUIRE_AUTHENTICATION: 'false',
    WEATHER_RISK_ENABLED: 'false',
    SOCIAL_SIGNALS_LIVE_ENABLED: 'false',
    DATABASE_URL: 'sqlite:///./demo_record.db',
    CORS_ORIGINS: `${frontendUrl},http://localhost:${frontendPort}`,
  },
);

const viteBin = path.join(frontendDir, 'node_modules', 'vite', 'bin', 'vite.js');
const frontendProc = startServer(
  process.execPath,
  [viteBin, '--host', '127.0.0.1', '--port', String(frontendPort), '--strictPort'],
  frontendDir,
  {
    VITE_API_BASE_URL: backendUrl,
  },
);

function killTree(pid) {
  if (!pid) return;
  try {
    if (process.platform === 'win32') {
      spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore' });
    } else {
      process.kill(-pid, 'SIGTERM');
    }
  } catch {
    // ignore
  }
}

let browser;
try {
  console.log('Waiting for backend and frontend servers...');
  await waitForHttp(`${backendUrl}/api/health`);
  await waitForHttp(`${frontendUrl}/`);
  console.log('Servers ready. Launching Chromium...');

  await fetch(`${backendUrl}/api/trips/trip-ladakh-2025/reset`, { method: 'POST' });

  browser = await chromium.launch({
    headless: true,
    args: ['--disable-dev-shm-usage'],
  });

  const recordingStartMs = Date.now();
  const ts = () => Number(((Date.now() - recordingStartMs) / 1000).toFixed(2));
  const timestamps = {};

  const context = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    recordVideo: {
      dir: tempVideoDir,
      size: { width: 1280, height: 720 },
    },
  });

  const page = await context.newPage();
  const pause = (ms) => page.waitForTimeout(ms);

  // 1. Demo login
  console.log('[1] Login...');
  await page.goto(`${frontendUrl}/#/login`, { waitUntil: 'networkidle' });
  const demoLoginBtn = page.getByRole('button', { name: /Continue as Demo Traveler/i });
  await demoLoginBtn.waitFor({ state: 'visible', timeout: 30_000 });
  await pause(1200);
  await demoLoginBtn.click();

  await page.getByRole('heading', { name: /Good (Morning|Afternoon|Evening)/i }).waitFor({ state: 'visible', timeout: 45_000 });
  await pause(1400);

  // 2. Ladakh trip
  await page.getByRole('button', { name: /^My Bookings$/i }).click();
  await page.getByRole('heading', { name: 'My Bookings' }).waitFor({ state: 'visible' });
  await pause(1000);

  const ladakhCard = page.locator('article', { hasText: '12 Sep' }).first();
  await ladakhCard.getByRole('button', { name: /View Details|Trip Summary/i }).click();
  await page.getByRole('heading', { name: "Aisha's Ladakh Expedition" }).waitFor({ state: 'visible' });
  await pause(1400);

  // 3. Dependency view
  console.log('[3] Dependency view...');
  const depsTab = page.getByRole('tab', { name: 'Dependencies' });
  await depsTab.click();
  await page.locator('.react-flow').first().waitFor({ state: 'visible', timeout: 15_000 }).catch(() => {});
  await depsTab.evaluate((el) => el.scrollIntoView({ block: 'start', behavior: 'instant' }));
  await pause(2200);
  timestamps.dependencyView = ts();
  await pause(800);

  // 4. Trigger a delay (with slider adjustment)
  console.log('[4] Trigger delay...');
  await page.getByRole('button', { name: /^Dashboard$/i }).first().click();
  await page.getByRole('button', { name: /Simulate Delays/i }).waitFor({ state: 'visible' });
  await pause(800);

  await page.getByRole('button', { name: /Simulate Delays/i }).click();
  const dialog = page.getByRole('dialog', { name: /Simulate a disruption/i });
  await dialog.waitFor({ state: 'visible' });
  await pause(800);

  await dialog.getByRole('button', { name: /Flight delay/i }).click();
  await pause(600);
  await dialog.getByLabel(/Which booking\?/i).selectOption('bom-del');
  await pause(600);

  const delaySlider = dialog.locator('input[type="range"]').first();
  if (await delaySlider.count()) {
    await delaySlider.fill('150');
    await delaySlider.dispatchEvent('change');
    await pause(700);
    await delaySlider.fill('180');
    await delaySlider.dispatchEvent('change');
  }
  await dialog.getByText(/node\(s\) affected/i).waitFor({ state: 'visible' });
  await pause(1400);

  await dialog.getByRole('button', { name: /Confirm Disruption/i }).click();
  await page.getByRole('heading', { name: /We found a safer way forward\./i }).waitFor({ state: 'visible', timeout: 30_000 });
  await pause(1200);

  // 5. Impact analysis
  console.log('[5] Impact analysis...');
  await page.getByRole('button', { name: /^My Bookings$/i }).click();
  await page.locator('article', { hasText: '12 Sep' }).first().getByRole('button', { name: /View Details|Trip Summary/i }).click();
  const impactHeading = page.getByRole('heading', { name: 'What this affects' });
  await impactHeading.waitFor({ state: 'visible' });
  await pause(800);
  await page.getByRole('tab', { name: 'Impact' }).evaluate((el) => el.scrollIntoView({ block: 'start', behavior: 'instant' }));
  await pause(2200);
  timestamps.impactAnalysis = ts();
  await pause(800);

  // 6. Recovery options with preference sliders (Settings) + priority toggles (Recovery)
  console.log('[6] Recovery & sliders...');
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await pause(500);
  await page.getByRole('button', { name: /See recovery options/i }).click();
  await page.getByRole('heading', { name: /We found a safer way forward\./i }).waitFor({ state: 'visible' });
  await pause(1400);

  await page.locator('button[aria-haspopup="menu"]').click();
  await pause(600);
  await page.getByRole('menuitem', { name: 'Settings' }).click();
  await page.getByText(/Cost vs Speed/i).waitFor({ state: 'visible' });
  await pause(900);

  const settingsSliders = page.locator('input[type="range"]');
  await settingsSliders.nth(0).fill('85');
  await settingsSliders.nth(0).dispatchEvent('change');
  await pause(900);
  await settingsSliders.nth(1).fill('25');
  await settingsSliders.nth(1).dispatchEvent('change');
  await pause(1200);

  await page.locator('button[title="Recovery Options"]').click();
  await page.getByRole('heading', { name: /We found a safer way forward\./i }).waitFor({ state: 'visible' });
  await pause(1000);

  const spendLess = page.getByRole('button', { name: /Spend less/i });
  if (await spendLess.count()) {
    await spendLess.first().evaluate((el) => el.scrollIntoView({ block: 'start', behavior: 'instant' }));
    await spendLess.first().click();
    await pause(1200);
  }
  const arriveSooner = page.getByRole('button', { name: /Arrive sooner/i });
  if (await arriveSooner.count()) {
    await arriveSooner.first().click();
    await pause(1200);
  }

  const applyBtn = page.getByRole('button', { name: /Apply Recovery & Re-Validate/i });
  await applyBtn.evaluate((el) => el.scrollIntoView({ block: 'center', behavior: 'instant' }));
  await pause(1400);
  timestamps.recoveryOptions = ts();
  await pause(800);

  // 7. Apply a plan & Before/After view
  console.log('[7] Apply plan & Before/After...');
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await pause(400);
  await applyBtn.click();
  const confirmDialog = page.getByRole('dialog', { name: /Apply this recovery\?/i });
  await confirmDialog.waitFor({ state: 'visible' });
  await pause(1200);

  await confirmDialog.getByRole('button', { name: /Confirm & Re-Validate/i }).click();
  await page.getByRole('heading', { name: /Your journey is back on track\./i }).waitFor({ state: 'visible', timeout: 30_000 });
  await pause(2000);

  const toastClose = page.locator('[role="status"] button, [aria-label="Close"], button:has(svg.lucide-x)').last();
  if (await toastClose.isVisible().catch(() => false)) {
    await toastClose.click().catch(() => {});
  }

  const beforeAfterHeading = page.getByRole('heading', { name: /Before vs After/i });
  if (await beforeAfterHeading.count()) {
    await beforeAfterHeading.scrollIntoViewIfNeeded();
    await page.evaluate(() => window.scrollBy({ top: 120, behavior: 'smooth' }));
    await pause(2600);
  } else {
    await page.evaluate(() => window.scrollBy({ top: 420, behavior: 'smooth' }));
    await pause(2600);
  }
  timestamps.beforeAfterView = ts();
  await pause(1000);

  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await pause(400);
  await page.getByRole('button', { name: /View updated itinerary/i }).click();
  await page.getByRole('heading', { name: "Aisha's Ladakh Expedition" }).waitFor({ state: 'visible' });
  await pause(1800);

  const elapsedMs = Date.now() - recordingStartMs;
  if (elapsedMs < 66_000) {
    const pad = 68_000 - elapsedMs;
    console.log(`Padding ${pad}ms to stay cleanly inside 60-90s window...`);
    await pause(pad);
  }
  timestamps.totalSec = ts();

  const videoPath = await page.video().path();
  await context.close();

  const targetWebm = path.join(demoDir, 'demo.webm');
  fs.copyFileSync(videoPath, targetWebm);
  console.log('Recorded video copied to:', targetWebm);
  console.log('Timestamps:', JSON.stringify(timestamps));
} catch (err) {
  console.error('DEMO RECORDING ERROR:', err);
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  killTree(frontendProc.pid);
  killTree(backendProc.pid);
  await new Promise((r) => setTimeout(r, 500));
  fs.rmSync(tempVideoDir, { recursive: true, force: true });
  for (const ext of ['', '-wal', '-shm']) {
    try {
      fs.rmSync(`${demoDbPath}${ext}`, { force: true });
    } catch {
      // ignore if locked
    }
  }
}
