import path from "node:path";

import { defineConfig } from "@playwright/test";

const frontendRoot =
  path.basename(process.cwd()).toLowerCase() === "frontend"
    ? process.cwd()
    : path.resolve(process.cwd(), "frontend");
const frontendPort = process.env.PLAYWRIGHT_FRONTEND_PORT ?? "3000";
const apiBaseUrl = process.env.PLAYWRIGHT_API_BASE_URL ?? "http://127.0.0.1:8000";
const reuseExistingServer = process.env.PLAYWRIGHT_REUSE_EXISTING_SERVER === "true";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: {
    baseURL: `http://127.0.0.1:${frontendPort}`,
    trace: "on-first-retry",
  },
  webServer: {
    command: `npm.cmd run start -- --hostname 127.0.0.1 --port ${frontendPort}`,
    cwd: frontendRoot,
    env: {
      API_BASE_URL: apiBaseUrl,
      NEXT_PUBLIC_API_BASE_URL: apiBaseUrl,
    },
    url: `http://127.0.0.1:${frontendPort}`,
    reuseExistingServer,
    timeout: 120_000,
  },
});
