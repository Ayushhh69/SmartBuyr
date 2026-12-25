import { useEffect, useRef, useState } from "react";
import { API_BASE, deleteJSON, postJSON } from "../app/api";
import { apiProblem, dayLabel } from "../app/hooks";
import { navigate } from "../app/route";
import { refreshSession, sessionEnded, signOut, useSession } from "../app/session";
import { Button, Link, StateBox } from "../components/ui";

function afterSignIn(next) {
  // only ever an address inside this app: a query string, never another site
  const safe = typeof next === "string" && next.startsWith("?") ? next : "?view=account";
  window.history.replaceState({ inApp: true, n: Date.now() }, "", `${window.location.pathname}${safe}`);
  window.dispatchEvent(new Event("smartbuyr:route"));
}

function SignIn({ token, next, failed }) {
  const session = useSession();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [step, setStep] = useState(token ? "link" : "email");
  const [status, setStatus] = useState({ kind: "idle", message: "" });
  const busy = status.kind === "busy";
  const used = useRef(false);

  // Arriving from the emailed link: exchange its token once.
  useEffect(() => {
    if (!token || used.current) return;
    used.current = true;
    postJSON("/api/auth/verify", { token })
      .then(() => refreshSession()).then(() => afterSignIn(next))
      .catch(err => { setStep("email"); setStatus({ kind: "error", message: err.detail || apiProblem(err) }); });
  }, [token, next]);

  const fail = err => setStatus({ kind: "error", message: err.detail || apiProblem(err) });
  const sendCode = e => {
    e.preventDefault();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) { setStatus({ kind: "error", message: "That address looks incomplete. Write it as name@example.com." }); return; }
    setStatus({ kind: "busy", message: "" });
    postJSON("/api/auth/request", { email: email.trim() })
      .then(() => { setStep("code"); setStatus({ kind: "idle", message: "" }); })
      .catch(fail);
  };
  const verify = e => {
    e.preventDefault();
    if (code.replace(/\D/g, "").length !== 6) { setStatus({ kind: "error", message: "Enter the 6-digit code from the email." }); return; }
    setStatus({ kind: "busy", message: "" });
    postJSON("/api/auth/verify", { email: email.trim(), code })
      .then(() => refreshSession()).then(() => afterSignIn(next))
      .catch(fail);
  };

  if (step === "link") return <div className="skel skel--row" role="status" aria-label="Signing you in" />;
  if (session.status === "offline") {
    return <StateBox error title="Sign-in is not reachable"><p>The SmartBuyr API did not answer. Check that the backend is running, then reload.</p></StateBox>;
  }
  if (session.status === "ready" && !session.emailSignIn && !session.googleSignIn) {
    return <StateBox title="Sign-in is not set up on this server"><p>The owner has not configured email sending or Google sign-in yet. Your watchlist still works in this browser.</p></StateBox>;
  }
  return (
    <div className="panel signin">
      {failed && <p className="help help--error" role="alert">The Google sign-in did not complete. Try again.</p>}
      {session.emailSignIn && step === "email" && (
        <form onSubmit={sendCode} noValidate className="dialog__form">
          <label className="field">
            <span className="field__label">Email address</span>
            <input className="input" type="email" name="email" autoComplete="email" inputMode="email" value={email}
              onChange={e => setEmail(e.target.value)} aria-invalid={status.kind === "error" ? "true" : undefined} aria-describedby="signin-help" />
          </label>
          <p className={status.kind === "error" ? "help help--error" : "help"} id="signin-help" role="status">
            {status.kind === "error" ? status.message : "SmartBuyr emails you a 6-digit code. There is no password."}
          </p>
          <div><Button type="submit" disabled={busy} aria-busy={busy || undefined}>{busy ? "Sending…" : "Email me a code"}</Button></div>
        </form>
      )}
      {step === "code" && (
        <form onSubmit={verify} noValidate className="dialog__form">
          <p role="status">A code is on its way to <b>{email.trim()}</b>. It works for 15 minutes.</p>
          <label className="field">
            <span className="field__label">6-digit code</span>
            <input className="input" type="text" name="code" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code}
              onChange={e => setCode(e.target.value)} aria-invalid={status.kind === "error" ? "true" : undefined} aria-describedby="code-help" />
          </label>
          <p className={status.kind === "error" ? "help help--error" : "help"} id="code-help" role="status">
            {status.kind === "error" ? status.message : "Nothing arrived? Check the spam folder, or go back and send another."}
          </p>
          <div className="chips">
            <Button type="submit" disabled={busy} aria-busy={busy || undefined}>{busy ? "Checking…" : "Sign in"}</Button>
            <Button variant="ghost" onClick={() => { setStep("email"); setCode(""); setStatus({ kind: "idle", message: "" }); }}>Use another address</Button>
          </div>
        </form>
      )}
      {session.googleSignIn && step === "email" && (
        <p><a className="btn" href={`${API_BASE}/api/auth/google/start`}>Continue with Google</a></p>
      )}
      <p className="small muted">By signing in you accept the <Link to={{ view: "terms" }}>terms</Link> and the <Link to={{ view: "privacy" }}>privacy notice</Link>.</p>
    </div>
  );
}

function Account({ user }) {
  const [confirm, setConfirm] = useState("");
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState({ kind: "idle", message: "" });
  const remove = e => {
    e.preventDefault();
    if (confirm.trim().toLowerCase() !== user.email) { setStatus({ kind: "error", message: "Type your account's email address exactly to confirm." }); return; }
    setStatus({ kind: "busy", message: "" });
    deleteJSON("/api/me", { confirm })
      .then(() => { sessionEnded(); navigate({}); })
      .catch(err => setStatus({ kind: "error", message: err.detail || apiProblem(err) }));
  };
  return (
    <div className="stack">
      <div className="panel">
        <dl className="kv kv--rows">
          <div><dt>Email</dt><dd data-testid="account-email">{user.email}</dd></div>
          <div><dt>Address verified</dt><dd>{user.email_verified ? "Yes" : "No"}</dd></div>
          <div><dt>Account opened</dt><dd>{dayLabel(user.created_at)}</dd></div>
        </dl>
        <div className="chips">
          <Link className="btn btn--sm" to={{ view: "saved" }}>Watchlist</Link>
          <Link className="btn btn--sm" to={{ view: "alerts" }}>Alerts</Link>
          <Button variant="ghost" className="btn--sm" onClick={() => signOut().then(() => navigate({}))}>Sign out</Button>
        </div>
      </div>

      <div className="panel">
        <h2 className="panel__title">Your data</h2>
        <p>Download everything SmartBuyr holds about this account: the watchlist, recently viewed, alerts and store-link clicks.</p>
        <p><a className="btn btn--sm" href={`${API_BASE}/api/me/export`} download>Download my data (JSON)</a></p>
      </div>

      <div className="panel">
        <h2 className="panel__title">Delete account</h2>
        <p>Deletes the account, its watchlist, its alerts and its sessions. This cannot be undone. Click counts stay, without your account id.</p>
        {!open ? <p><Button variant="danger" className="btn--sm" onClick={() => setOpen(true)}>Delete my account</Button></p> : (
          <form onSubmit={remove} noValidate className="dialog__form">
            <label className="field">
              <span className="field__label">Type {user.email} to confirm</span>
              <input className="input" type="email" name="confirm" autoComplete="off" value={confirm} onChange={e => setConfirm(e.target.value)}
                aria-invalid={status.kind === "error" ? "true" : undefined} aria-describedby="delete-help" />
            </label>
            <p className={status.kind === "error" ? "help help--error" : "help"} id="delete-help" role="status">{status.kind === "error" ? status.message : ""}</p>
            <div className="chips">
              <Button type="submit" variant="danger" disabled={status.kind === "busy"}>Delete for good</Button>
              <Button variant="ghost" onClick={() => { setOpen(false); setConfirm(""); setStatus({ kind: "idle", message: "" }); }}>Keep my account</Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

export default function AccountPage({ token, next, failed }) {
  const session = useSession();
  const user = session.user;
  // A signed-in visitor who was sent here to sign in goes straight back to where they were.
  useEffect(() => { if (user && next && next.startsWith("?")) afterSignIn(next); }, [user, next]);
  return (
    <main id="main" className="screen screen--narrow">
      <div className="container">
        <div className="screen__head">
          <h1 className="screen__title">{user ? "Account" : "Sign in"}</h1>
          {!user && <p className="muted">An account keeps your watchlist and alerts on every device, and is where alert emails go.</p>}
        </div>
        {session.status === "loading" && <div className="skel skel--row" role="status" aria-label="Checking your sign-in" />}
        {session.status !== "loading" && (user ? <Account user={user} /> : <SignIn token={token} next={next} failed={failed} />)}
      </div>
    </main>
  );
}
