// Demo sign-in (FR-AUTH-01 to FR-AUTH-05): labelled as demo authentication; the token is kept in memory only.

import { useState, type FormEvent } from "react";

import { ErrorBanner } from "../components/common";
import { useSession } from "../session/SessionContext";

export function LoginScreen() {
  const { api, signIn } = useSession();
  const [userId, setUserId] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const reply = await api.login(userId, password);
      signIn({ token: reply.token, user_id: reply.user_id, role: reply.role });
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
      setPassword("");
    }
  }

  return (
    <main className="login login-page">
      <section className="login-story">
        <div className="login-brand"><span className="brand-mark">T</span><span>TRACE</span></div>
        <p className="eyebrow">COLD-CHAIN DECISION SUPPORT</p>
        <h1>Make the next move with confidence.</h1>
        <p className="login-description">Explore disruption impact, compare recovery options, and review traceable evidence before a human decision.</p>
        <div className="login-capabilities"><span>Impact visibility</span><span>Recovery comparison</span><span>Human approval</span></div>
      </section>
      <section className="login-access">
        <form onSubmit={submit} className="card login-form">
          <div><h2>Welcome to TRACE</h2><p className="muted small">Sign in to open the demonstration workspace.</p></div>
          <label>User ID <input value={userId} onChange={(e) => setUserId(e.target.value)} autoComplete="username" required /></label>
          <label>Password <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                                 autoComplete="current-password" required /></label>
          <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
          <ErrorBanner error={error} />
        </form>
        <p className="disclaimer">Demo authentication — not production security.</p>
      </section>
    </main>
  );
}
