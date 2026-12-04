import { defineConfig } from "@playwright/test";
import live from "./playwright.live.config";

export default defineConfig({
  ...live,
  testDir: "./research-benchmark-live-e2e",
  webServer: {
    command: "../.venv/bin/python ../tests/research_browser_server.py",
    url: "http://127.0.0.1:4175/health",
    reuseExistingServer: false,
    env: { PCG_BROWSER_EXECUTION: "1", PCG_BROWSER_LIVE: "1", PCG_BROWSER_BENCHMARK: "1" },
  },
});
