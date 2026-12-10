import { defineConfig, devices } from "@playwright/test";
import path from "node:path";

const frontendDirectory = __dirname;
const projectRoot = path.resolve(frontendDirectory, "..");
const apiPort = 38100;
const frontendPort = 3301;
const apiBaseUrl = `http://127.0.0.1:${apiPort}`;
const frontendBaseUrl = `http://127.0.0.1:${frontendPort}`;

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: "list",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: frontendBaseUrl,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `${path.join(projectRoot, ".venv/bin/python")} -m backend.app.main`,
      cwd: projectRoot,
      url: `${apiBaseUrl}/api/v1/health`,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        ...process.env,
        API_HOST: "127.0.0.1",
        API_PORT: String(apiPort),
        DATABASE_URL: "",
        GREENSHIELD_PROJECT_ROOT: projectRoot,
        GREENSHIELD_DATA_DIR: path.join(projectRoot, "data"),
        GREENSHIELD_CORS_ORIGINS: frontendBaseUrl,
      },
    },
    {
      command: `npm run dev -- --hostname 127.0.0.1 --port ${frontendPort}`,
      cwd: frontendDirectory,
      url: frontendBaseUrl,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        ...process.env,
        NEXT_PUBLIC_API_BASE_URL: apiBaseUrl,
      },
    },
  ],
});
