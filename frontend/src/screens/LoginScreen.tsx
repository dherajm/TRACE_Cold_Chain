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
        <ShipRoute />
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

function ShipRoute() {
  return (
    <div className="ship-route" aria-hidden="true">
      <svg viewBox="0 0 360 104" role="presentation">
        <path id="trace-ship-route" className="ship-route-line" d="M 26 76 C 94 76, 93 24, 166 35 S 264 91, 334 34" />
        <circle className="ship-route-node" cx="26" cy="76" r="5" />
        <circle className="ship-route-node destination" cx="334" cy="34" r="5" />
        <g className="ship-route-static" transform="translate(178 35) rotate(7)">
          <ShipIcon />
        </g>
        <g className="ship-route-animation">
          <g className="ship-route-vessel">
            <ShipIcon />
          </g>
          <animateMotion dur="28s" repeatCount="indefinite" rotate="auto">
            <mpath href="#trace-ship-route" />
          </animateMotion>
        </g>
      </svg>
      <span className="ship-route-caption">A clearer route through disruption</span>
    </div>
  );
}

function ShipIcon() {
  return (
    <g className="ship-icon" transform="translate(-14 -10)">
      <path className="ship-hull" d="M 1 14 L 27 14 L 23 20 L 7 20 Z" />
      <rect className="ship-container container-a" x="5" y="7" width="8" height="6" rx=".7" />
      <rect className="ship-container container-b" x="14" y="7" width="8" height="6" rx=".7" />
      <path className="ship-wake" d="M 2 23 C 7 24 11 24 15 23" />
    </g>
  );
}
