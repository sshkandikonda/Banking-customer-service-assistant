import { useState } from "react";

export default function SignIn({ onSignIn, error }) {
  const [busy, setBusy] = useState(false);

  async function handleClick() {
    setBusy(true);
    try {
      await onSignIn();
    } catch {
      setBusy(false);
    }
  }

  return (
    <main className="card sign-in">
      <h2>Sign in</h2>
      <p>You will be taken to the bank's secure sign-in page.</p>
      <button type="button" onClick={handleClick} disabled={busy}>
        {busy ? "Redirecting…" : "Sign in"}
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </main>
  );
}
