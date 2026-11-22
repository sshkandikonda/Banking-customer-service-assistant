import { expect, test } from "@playwright/test";
import { signIn, signedInAs } from "./helpers.js";

test("the page is served over TLS with security headers", async ({ page }) => {
  const response = await page.goto("/");
  expect(response.securityDetails()).not.toBeNull();
  const headers = response.headers();
  expect(headers["strict-transport-security"]).toContain("max-age");
  expect(headers["content-security-policy"]).toContain("default-src 'self'");
  expect(headers["x-frame-options"]).toBe("DENY");
});

test("plain HTTP is redirected to HTTPS", async ({ request }) => {
  const response = await request.get("http://localhost:8080/anything", { maxRedirects: 0 });
  expect(response.status()).toBe(301);
  expect(response.headers().location).toBe("https://localhost:8443/anything");
});

test("a customer signs in through Keycloak and signs out again", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("a wrong password keeps the customer signed out", async ({ page }) => {
  await signIn(page, "priya", "definitely-wrong-password");
  await expect(page.getByText("Invalid username or password.")).toBeVisible();
  await expect(page.getByText("Signed in as")).toHaveCount(0);
});

test("the access token is not stored where scripts can read it", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }));
  expect(stored).not.toContain("access_token");
  expect(stored).not.toMatch(/eyJ[A-Za-z0-9_-]{10,}\./);
});

test("a reload signs in again without asking for the password (single sign-on)", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  await page.reload();
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Signed in as Priya Shah")).toBeVisible();
});

test("the API refuses a call without a token", async ({ request }) => {
  const response = await request.post("/api/chat", { data: { message: "hi" } });
  expect(response.status()).toBe(401);
});

test("Keycloak's admin console is not reachable from outside", async ({ request }) => {
  for (const path of ["/auth/admin/master/console/", "/auth/realms/master", "/auth/metrics"]) {
    expect((await request.get(path)).status()).toBe(404);
  }
});
