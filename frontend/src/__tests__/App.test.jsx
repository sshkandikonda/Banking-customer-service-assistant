import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../App.jsx";
import { completeSignIn, resetCallbackForTests } from "../auth.js";

function fakeManager(user) {
  return {
    getUser: vi.fn().mockResolvedValue(user),
    signinRedirect: vi.fn().mockResolvedValue(undefined),
    signinRedirectCallback: vi.fn().mockResolvedValue(user),
    signoutRedirect: vi.fn().mockResolvedValue(undefined),
    events: {
      addUserLoaded: vi.fn(),
      removeUserLoaded: vi.fn(),
      addAccessTokenExpired: vi.fn(),
      removeAccessTokenExpired: vi.fn(),
      addSilentRenewError: vi.fn(),
      removeSilentRenewError: vi.fn(),
    },
  };
}

const user = { access_token: "tok", expired: false, profile: { name: "Priya Shah" } };

describe("App", () => {
  it("offers sign-in when nobody is signed in, and redirects to Keycloak", async () => {
    resetCallbackForTests();
    const manager = fakeManager(null);
    render(<App manager={manager} />);
    const button = await screen.findByRole("button", { name: "Sign in" });
    await userEvent.click(button);
    expect(manager.signinRedirect).toHaveBeenCalled();
  });

  it("shows the chat for a signed-in customer", async () => {
    resetCallbackForTests();
    render(<App manager={fakeManager(user)} />);
    expect(await screen.findByText("Signed in as Priya Shah")).toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toBeInTheDocument();
  });

  it("treats an expired token as signed out", async () => {
    resetCallbackForTests();
    render(<App manager={fakeManager({ ...user, expired: true })} />);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("signs out through Keycloak", async () => {
    resetCallbackForTests();
    const manager = fakeManager(user);
    render(<App manager={manager} />);
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(manager.signoutRedirect).toHaveBeenCalled());
  });
});

describe("completeSignIn", () => {
  it("handles the redirect from Keycloak exactly once", async () => {
    resetCallbackForTests();
    const manager = fakeManager(user);
    const location = { search: "?code=abc&state=xyz" };
    await Promise.all([completeSignIn(manager, location), completeSignIn(manager, location)]);
    expect(manager.signinRedirectCallback).toHaveBeenCalledTimes(1);
  });

  it("reports a refused sign-in", async () => {
    resetCallbackForTests();
    await expect(completeSignIn(fakeManager(null), { search: "?error=access_denied" })).rejects.toThrow("refused");
  });
});
