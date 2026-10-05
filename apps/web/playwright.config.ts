import { defineConfig, devices } from "@playwright/test";
const port = Number(process.env.REPOSCOPE_E2E_PORT || "5173");
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error("Invalid E2E port");
export default defineConfig({
  testDir: "./tests",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    ...devices["Desktop Chrome"],
    channel: "chrome",
    viewport: { width: 1440, height: 900 },
  },
  webServer: {
    command: `npm run dev -- --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: process.env.REPOSCOPE_E2E_REUSE !== "0",
  },
  reporter: "list",
});
