import { useEffect, useState } from "react";
import { completeSignIn, userManager } from "./auth.js";
import Chat from "./components/Chat.jsx";
import SignIn from "./components/SignIn.jsx";

function toAuth(user) {
  if (!user || user.expired) {
    return null;
  }
  return { token: user.access_token, name: user.profile?.name || user.profile?.preferred_username || "customer" };
}

export default function App({ manager = userManager }) {
  const [auth, setAuth] = useState(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    completeSignIn(manager)
      .then((user) => active && setAuth(toAuth(user)))
      .catch((exception) => active && setError(exception.message || "Sign-in failed."))
      .finally(() => active && setReady(true));

    // Silent refresh gives a new access token every few minutes. The chat keeps working.
    const refreshed = (user) => setAuth(toAuth(user));
    const lost = () => setAuth(null);
    manager.events.addUserLoaded(refreshed);
    manager.events.addAccessTokenExpired(lost);
    manager.events.addSilentRenewError(lost);
    return () => {
      active = false;
      manager.events.removeUserLoaded(refreshed);
      manager.events.removeAccessTokenExpired(lost);
      manager.events.removeSilentRenewError(lost);
    };
  }, [manager]);

  async function signOut() {
    setAuth(null);
    await manager.signoutRedirect();
  }

  return (
    <div className="app">
      <header className="app-header">
        <h1>Banking Assistant</h1>
        {auth && <span className="who">Signed in as {auth.name}</span>}
      </header>
      {!ready ? (
        <main className="card">
          <p>Loading…</p>
        </main>
      ) : auth ? (
        <Chat auth={auth} onSignOut={signOut} onSessionLost={() => setAuth(null)} />
      ) : (
        <SignIn onSignIn={() => manager.signinRedirect()} error={error} />
      )}
    </div>
  );
}
