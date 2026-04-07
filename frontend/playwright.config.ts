import path from "node:path";

import { defineConfig } from "@playwright/test";

const runningFromFrontend = path.basename(process.cwd()).toLowerCase() === "frontend";
const frontendRoot =
  runningFromFrontend
    ? process.cwd()
    : path.resolve(process.cwd(), "frontend");
const npmCommand = process.platform === "win32" ? "npm.cmd" : "npm";
const frontendPort = process.env.PLAYWRIGHT_FRONTEND_PORT ?? "3000";
const apiBaseUrl = process.env.PLAYWRIGHT_API_BASE_URL ?? "http://127.0.0.1:8000";
const reuseExistingServer = process.env.PLAYWRIGHT_REUSE_EXISTING_SERVER === "true";
const configuredWorkers = Number.parseInt(process.env.PLAYWRIGHT_WORKERS ?? "", 10);
const playwrightWorkers = Number.isFinite(configuredWorkers) && configuredWorkers > 0 ? configuredWorkers : 1;
const webServerCommand = runningFromFrontend
  ? `${npmCommand} run start -- --hostname 127.0.0.1 --port ${frontendPort}`
  : `${npmCommand} --prefix frontend run start -- --hostname 127.0.0.1 --port ${frontendPort}`;

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  workers: playwrightWorkers,
  use: {
    baseURL: `http://127.0.0.1:${frontendPort}`,
    trace: "on-first-retry",
  },
  webServer: {
    command: webServerCommand,
    cwd: runningFromFrontend ? frontendRoot : process.cwd(),
    env: {
      API_BASE_URL: apiBaseUrl,
      NEXT_PUBLIC_API_BASE_URL: apiBaseUrl,
    },
    url: `http://127.0.0.1:${frontendPort}`,
    reuseExistingServer,
    timeout: 120_000,
  },
});
