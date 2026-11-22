import { InMemoryWebStorage, UserManager, WebStorageStateStore } from "oidc-client-ts";

// Sign-in is Keycloak's job. The app uses the authorization code flow with PKCE: the browser is
// sent to Keycloak, the customer signs in there, and the app gets back a short-lived access token.
//
// The tokens live only in memory, so no script on the page can read them from storage, and a
// reload means a fresh sign-in (instant while the Keycloak session is alive). Only the short-lived
// sign-in state (the PKCE verifier) uses sessionStorage, because it has to survive the redirect.
export function createUserManager(origin = window.location.origin) {
  return new UserManager({
    authority: `${origin}/auth/realms/bank`,
    client_id: "banking-web",
    redirect_uri: `${origin}/`,
    post_logout_redirect_uri: `${origin}/`,
    response_type: "code",
    // "banking-assistant" is a default scope of this client, so its claims arrive without asking.
    scope: "openid",
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
    stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
    automaticSilentRenew: true,
  });
}

export const userManager = createUserManager();

let callback = null;

// The redirect back from Keycloak can be handled only once (the code is single-use), and React may
// run an effect twice in development, so the work is shared.
export function completeSignIn(manager = userManager, location = window.location) {
  if (!callback) {
    const params = new URLSearchParams(location.search);
    if (params.has("error")) {
      callback = Promise.reject(new Error("Sign-in was cancelled or refused."));
    } else if (params.has("code") && params.has("state")) {
      callback = manager.signinRedirectCallback().then((user) => {
        window.history.replaceState({}, "", "/");
        return user;
      });
    } else {
      callback = manager.getUser();
    }
  }
  return callback;
}

export function resetCallbackForTests() {
  callback = null;
}
