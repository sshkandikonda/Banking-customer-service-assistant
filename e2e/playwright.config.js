import { defineConfig } from "@playwright/test";

// Runs inside the Playwright container, which shares Caddy's network, so localhost:8443 is the real
// public door of the stack (TLS, gateway, Keycloak, API, database, fake model behind it).
export default defineConfig({
  testDir: "./tests",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [["list"], ["html", { open: "never", outputFolder: "report" }]],
  use: {
    baseURL: "https://localhost:8443",
    ignoreHTTPSErrors: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
