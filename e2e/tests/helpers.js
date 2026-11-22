import { expect } from "@playwright/test";

export const PASSWORD = process.env.DEMO_PASSWORD;

// Sign in through the real Keycloak page, exactly as a customer would.
export async function signIn(page, username, password = PASSWORD) {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(password);
  await page.locator("#kc-login").click();
}

export async function signedInAs(page, username, name) {
  await signIn(page, username);
  await expect(page.getByText(`Signed in as ${name}`)).toBeVisible();
}

export async function ask(page, text) {
  await page.getByLabel("Message").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
}
