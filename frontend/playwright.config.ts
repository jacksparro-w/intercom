import fs from "node:fs";
import { defineConfig } from "@playwright/test";

const SYSTEM_CHROME = [
  "/opt/ms-playwright/chromium-1255/chrome-linux64/chrome",
  "/usr/bin/google-chrome",
].find((p) => fs.existsSync(p));

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  expect: {
    timeout: 15_000,
  },
  reporter: [["list"]],
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    launchOptions: {
      ...(SYSTEM_CHROME ? { executablePath: SYSTEM_CHROME } : {}),
      args: [
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-dev-shm-usage",
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
      ],
    },
  },
  webServer: [
    {
      command:
        "cd ../backend && .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000",
      url: "http://localhost:8000/api/health",
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: "pnpm dev --port 3000",
      url: "http://localhost:3000/login",
      reuseExistingServer: true,
      timeout: 90_000,
    },
  ],
});
