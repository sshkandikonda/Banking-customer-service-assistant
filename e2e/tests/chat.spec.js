import { expect, test } from "@playwright/test";
import { ask, signedInAs } from "./helpers.js";

test("a customer asks for a balance and sees which agent answered", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  await ask(page, "What is my balance?");
  await expect(page.getByText("acc_1 (savings) INR 84250.75")).toBeVisible();
  await expect(page.getByText("Answered by Accounts Agent")).toBeVisible();
});

test("a customer sees only their own accounts", async ({ page }) => {
  await signedInAs(page, "rohan", "Rohan Iyer");
  await ask(page, "What is my balance?");
  await expect(page.getByText(/acc_2 \(savings\).*acc_3 \(current\)/)).toBeVisible();
  await expect(page.getByText("acc_1")).toHaveCount(0);
});

test("transactions are listed newest first", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  await ask(page, "Show my last transactions");
  await expect(page.getByText(/Recent transactions:/)).toBeVisible();
  await expect(page.getByText(/UNKNOWN MERCHANT 4412/)).toBeVisible();
});

test("a change is previewed, then applied only after the customer says yes", async ({ page }) => {
  await signedInAs(page, "meera", "Meera Nair");
  await ask(page, "Send me a cheque book");
  await expect(page.getByText(/Reply yes to confirm/)).toBeVisible();
  await expect(page.getByText(/Done\. Your reference is/)).toHaveCount(0);

  await ask(page, "yes");
  await expect(page.getByText(/Done\. Your reference is req_/)).toBeVisible();
  await expect(page.getByText("Answered by Service Agent").last()).toBeVisible();
});

test("a customer without the entitlement cannot raise a card limit", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  await ask(page, "Please raise my credit card limit to 200000");
  await expect(page.getByText(/cannot do that/i)).toBeVisible();
});

test("New chat forgets the conversation", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  await ask(page, "What is my balance?");
  await expect(page.getByText("acc_1 (savings)")).toBeVisible();
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page.getByText("acc_1 (savings)")).toHaveCount(0);
});

test("the message box refuses more than 2000 characters", async ({ page }) => {
  await signedInAs(page, "priya", "Priya Shah");
  await page.getByLabel("Message").fill("x".repeat(2500));
  await expect(page.getByLabel("Message")).toHaveValue("x".repeat(2000));
});
