import { FormEvent, useState } from "react";
import { api } from "../api";
import { Button, ErrorNote, Field, Note } from "../components/ui";

function passwordProblems(p: string): string[] {
  const out = [];
  if (p.length < 10) out.push("at least 10 characters");
  if (p.toLowerCase() === p || p.toUpperCase() === p) out.push("upper and lower case");
  if (!/\d/.test(p)) out.push("a digit");
  return out;
}

export function Setup(props: { code?: string; onDone: () => void }) {
  const [code, setCode] = useState(props.code ?? "");
  const [username, setUsername] = useState("owner");
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const problems = password ? passwordProblems(password) : [];

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password !== password2) return setError("The passwords don't match.");
    if (pin && !/^\d{4,8}$/.test(pin)) return setError("The PIN must be 4–8 digits.");
    setBusy(true);
    setError(null);
    try {
      await api.post("/setup", { setup_code: code.trim(), username: username.trim(), password, pin: pin || null });
      props.onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <form className="card stack" onSubmit={submit}>
        <div className="brand" style={{ padding: 0 }}>
          <div className="brand-ring" aria-hidden="true" />
          <div>
            <b>JARVIS</b>
            <span>First-time setup</span>
          </div>
        </div>
        <h1>Create the owner account</h1>
        <p className="muted">
          The owner manages JARVIS, approves sensitive actions and adds household members. The setup code is shown in the JARVIS
          log and on this page only when it is opened on the JARVIS machine itself.
        </p>
        <Field label="Setup code">
          <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="XXXX-XXXX-XXXX" autoComplete="off" required />
        </Field>
        <Field label="Username">
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required />
        </Field>
        <Field label="Password" hint={problems.length ? `Needs ${problems.join(", ")}.` : password ? "Looks good." : "10+ characters, mixed case and a digit."}>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required />
        </Field>
        <Field label="Repeat password">
          <input type="password" value={password2} onChange={(e) => setPassword2(e.target.value)} autoComplete="new-password" required />
        </Field>
        <Field label="PIN (optional)" hint="4–8 digits. A quick way to approve sensitive actions; never spoken aloud.">
          <input type="password" inputMode="numeric" value={pin} onChange={(e) => setPin(e.target.value)} autoComplete="off" />
        </Field>
        <ErrorNote error={error} />
        <Button variant="primary" type="submit" disabled={busy || problems.length > 0 || !code}>
          {busy ? "Creating…" : "Create owner and sign in"}
        </Button>
        <Note>JARVIS never asks for your passwords by voice.</Note>
      </form>
    </div>
  );
}

export function Login(props: { onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/login", { username, password });
      props.onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setPassword("");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="auth">
      <form className="card stack" onSubmit={submit}>
        <div className="brand" style={{ padding: 0 }}>
          <div className="brand-ring" aria-hidden="true" />
          <div>
            <b>JARVIS</b>
            <span>Control Centre</span>
          </div>
        </div>
        <h1>Sign in</h1>
        <Field label="Username">
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
        </Field>
        <Field label="Password">
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        </Field>
        <ErrorNote error={error} />
        <Button variant="primary" type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </Button>
        <p className="muted small">
          Forgotten the owner password? On the JARVIS machine run <code>jarvis-recovery reset-password &lt;username&gt;</code>.
        </p>
      </form>
    </div>
  );
}
