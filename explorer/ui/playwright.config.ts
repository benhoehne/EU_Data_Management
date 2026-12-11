import { defineConfig, devices } from "@playwright/test";

// UI against the Vite dev build with the synthetic mock backend (src/mock/backend.ts): there is no
// Tauri runtime in a plain browser. Port 1421 so a running `tauri dev` (1420) is not disturbed.
// `PORT=5190 npm run test:e2e` runs on another port, so parallel agents never reuse each other's dev server.
const PORT = Number(process.env.PORT ?? 1421);

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${PORT}`,
    locale: "en-GB",
    timezoneId: "Europe/Brussels",
    trace: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npm run dev -- --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}`,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
