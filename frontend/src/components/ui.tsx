import { ReactNode, useEffect, useId, useRef, useState } from "react";

export function Card(props: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; subtitle?: ReactNode }) {
  return (
    <section className={`card ${props.className ?? ""}`}>
      {(props.title || props.actions) && (
        <header className="card-head">
          <div>
            {props.title && <h2>{props.title}</h2>}
            {props.subtitle && <p className="muted small">{props.subtitle}</p>}
          </div>
          {props.actions && <div className="row gap">{props.actions}</div>}
        </header>
      )}
      {props.children}
    </section>
  );
}

export function PageHeader(props: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{props.title}</h1>
        {props.subtitle && <p className="muted">{props.subtitle}</p>}
      </div>
      {props.actions && <div className="row gap">{props.actions}</div>}
    </div>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" | "default"; small?: boolean };

export function Button({ variant = "default", small, className, ...rest }: BtnProps) {
  return <button type="button" className={`btn btn-${variant} ${small ? "btn-sm" : ""} ${className ?? ""}`} {...rest} />;
}

export function Badge(props: { tone?: "ok" | "warn" | "bad" | "info" | "dim" | "thinking"; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${props.tone ?? "dim"}`} title={props.title}>
      {props.children}
    </span>
  );
}

/** A purple pulsing dot and "Thinking…", matching the light ring while JARVIS works out an answer. */
export function Thinking({ label = "Thinking…" }: { label?: string }) {
  return (
    <span className="thinking" role="status">
      <span className="dot dot-thinking" aria-hidden="true" />
      {label}
    </span>
  );
}

/** Friendly names for a voice pipeline's state. */
export function voiceStateLabel(state: string): string {
  return { processing: "Thinking…", listening: "Listening", speaking: "Speaking", idle: "Idle" }[state] ?? state;
}

export function StateBadge({ state }: { state: string }) {
  const tone = ["running", "ok", "online", "idle", "approved", "connected", "enabled"].includes(state)
    ? "ok"
    : ["failed", "error", "offline", "denied"].includes(state)
      ? "bad"
      : ["restarting", "starting", "pending", "listening", "thinking", "speaking"].includes(state)
        ? "warn"
        : "dim";
  return <Badge tone={tone}>{state}</Badge>;
}

export function Field(props: { label: ReactNode; hint?: ReactNode; children: ReactNode; wide?: boolean }) {
  return (
    <label className={`field ${props.wide ? "field-wide" : ""}`}>
      <span className="field-label">{props.label}</span>
      {props.children}
      {props.hint && <span className="field-hint">{props.hint}</span>}
    </label>
  );
}

export function Toggle(props: { checked: boolean; onChange: (v: boolean) => void; label?: ReactNode; disabled?: boolean }) {
  return (
    <label className={`toggle ${props.disabled ? "disabled" : ""}`}>
      <input type="checkbox" checked={props.checked} disabled={props.disabled} onChange={(e) => props.onChange(e.target.checked)} />
      <span className="toggle-track" aria-hidden="true">
        <span className="toggle-thumb" />
      </span>
      {props.label && <span>{props.label}</span>}
    </label>
  );
}

export function Meter(props: { value: number; label: string; detail?: string }) {
  const v = Math.max(0, Math.min(100, props.value));
  const tone = v > 90 ? "bad" : v > 75 ? "warn" : "ok";
  return (
    <div className="meter">
      <div className="row between">
        <span className="muted small">{props.label}</span>
        <span className="mono">{v.toFixed(0)}%</span>
      </div>
      <div className="meter-track" role="meter" aria-valuenow={v} aria-valuemin={0} aria-valuemax={100} aria-label={props.label}>
        <div className={`meter-fill fill-${tone}`} style={{ width: `${v}%` }} />
      </div>
      {props.detail && <span className="muted small">{props.detail}</span>}
    </div>
  );
}

export function Empty(props: { children: ReactNode }) {
  return <div className="empty">{props.children}</div>;
}

export function ErrorNote(props: { error: string | null | undefined }) {
  if (!props.error) return null;
  return <div className="note note-bad">{props.error}</div>;
}

export function Note(props: { tone?: "info" | "warn" | "bad" | "ok"; children: ReactNode }) {
  return <div className={`note note-${props.tone ?? "info"}`}>{props.children}</div>;
}

export function Loading() {
  return <div className="loading" aria-busy="true">Loading…</div>;
}

export function Modal(props: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && props.onClose();
    window.addEventListener("keydown", onKey);
    ref.current?.querySelector<HTMLElement>("input, select, textarea, button")?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [props]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && props.onClose()}>
      <div className={`modal ${props.wide ? "modal-wide" : ""}`} role="dialog" aria-modal="true" aria-label={props.title} ref={ref}>
        <header className="card-head">
          <h2>{props.title}</h2>
          <Button variant="ghost" small onClick={props.onClose} aria-label="Close">
            ✕
          </Button>
        </header>
        <div className="modal-body">{props.children}</div>
        {props.footer && <footer className="modal-foot">{props.footer}</footer>}
      </div>
    </div>
  );
}

/** Asks for the password or PIN again before a sensitive change; the server checks it independently. */
export function ReauthDialog(props: {
  title: string;
  description: ReactNode;
  confirmLabel?: string;
  danger?: boolean;
  onConfirm: (cred: { password?: string; pin?: string }) => Promise<boolean | void>;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<"password" | "pin">("pin");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const id = useId();
  const submit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!value) return;
    setBusy(true);
    const ok = await props.onConfirm(mode === "pin" ? { pin: value } : { password: value });
    setBusy(false);
    if (ok !== false) props.onClose();
    else setValue("");
  };
  return (
    <Modal
      title={props.title}
      onClose={props.onClose}
      footer={
        <>
          <Button variant="ghost" onClick={props.onClose}>
            Cancel
          </Button>
          <Button variant={props.danger ? "danger" : "primary"} disabled={!value || busy} onClick={() => void submit()}>
            {busy ? "Checking…" : props.confirmLabel ?? "Confirm"}
          </Button>
        </>
      }
    >
      <form onSubmit={submit} className="stack">
        <div className="muted">{props.description}</div>
        <div className="seg" role="tablist">
          <button type="button" className={mode === "pin" ? "on" : ""} onClick={() => setMode("pin")}>
            PIN
          </button>
          <button type="button" className={mode === "password" ? "on" : ""} onClick={() => setMode("password")}>
            Password
          </button>
        </div>
        <Field label={mode === "pin" ? "Your PIN" : "Your password"}>
          <input
            id={id}
            type="password"
            inputMode={mode === "pin" ? "numeric" : undefined}
            autoComplete={mode === "pin" ? "off" : "current-password"}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            autoFocus
          />
        </Field>
        <p className="muted small">Voice recognition is never accepted for this; it needs your password or PIN.</p>
      </form>
    </Modal>
  );
}

export function Confirm(props: { title: string; children: ReactNode; confirmLabel?: string; danger?: boolean; onConfirm: () => void | Promise<void>; onClose: () => void }) {
  return (
    <Modal
      title={props.title}
      onClose={props.onClose}
      footer={
        <>
          <Button variant="ghost" onClick={props.onClose}>
            Cancel
          </Button>
          <Button
            variant={props.danger ? "danger" : "primary"}
            onClick={async () => {
              await props.onConfirm();
              props.onClose();
            }}
          >
            {props.confirmLabel ?? "Confirm"}
          </Button>
        </>
      }
    >
      {props.children}
    </Modal>
  );
}

export function Tabs<T extends string>(props: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {props.tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={props.value === t.id} className={props.value === t.id ? "on" : ""} onClick={() => props.onChange(t.id)}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function KeyValue(props: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {props.items.map(([k, v], i) => (
        <div key={i}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Json({ value }: { value: unknown }) {
  return <pre className="json">{JSON.stringify(value, null, 2)}</pre>;
}

// ---------------------------------------------------------------- icons (inline, no icon font)
const paths: Record<string, string> = {
  overview: "M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z",
  devices: "M12 2a7 7 0 0 0-7 7v6a7 7 0 0 0 14 0V9a7 7 0 0 0-7-7zm0 4a3 3 0 1 1 0 6 3 3 0 0 1 0-6z",
  ai: "M12 2l2.4 5.6L20 10l-5.6 2.4L12 18l-2.4-5.6L4 10l5.6-2.4L12 2zm7 13l1 2.5 2.5 1-2.5 1-1 2.5-1-2.5-2.5-1 2.5-1 1-2.5z",
  voice: "M12 14a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V21h2v-3.1A7 7 0 0 0 19 11h-2z",
  integrations: "M10 3H3v7h7V3zm11 0h-7v7h7V3zM10 14H3v7h7v-7zm7 0h-3v3h3v4h3v-4h-3v-3z",
  automations: "M13 2L4 14h7l-1 8 9-12h-7l1-8z",
  plugins: "M20 11h-2V7a2 2 0 0 0-2-2h-4V3a2 2 0 1 0-4 0v2H4a2 2 0 0 0-2 2v4h2a2 2 0 1 1 0 4H2v4a2 2 0 0 0 2 2h4v-2a2 2 0 1 1 4 0v2h4a2 2 0 0 0 2-2v-4h2a2 2 0 1 0 0-4z",
  terminal: "M3 4h18v16H3V4zm2 4l4 4-4 4 1.4 1.4L12 12 6.4 6.6 5 8zm7 8h6v-2h-6v2z",
  logs: "M4 4h16v2H4V4zm0 5h16v2H4V9zm0 5h10v2H4v-2zm0 5h16v2H4v-2z",
  updates: "M12 4V1L8 5l4 4V6a6 6 0 1 1-6 6H4a8 8 0 1 0 8-8z",
  settings:
    "M19.4 13a7.5 7.5 0 0 0 0-2l2.1-1.6-2-3.4-2.5 1a7.4 7.4 0 0 0-1.7-1L15 3h-4l-.4 3a7.4 7.4 0 0 0-1.7 1l-2.5-1-2 3.4L6.6 11a7.5 7.5 0 0 0 0 2l-2.1 1.6 2 3.4 2.5-1c.5.4 1.1.7 1.7 1l.3 3h4l.4-3c.6-.3 1.2-.6 1.7-1l2.5 1 2-3.4-2.2-1.6zM13 15.5a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7z",
  shield: "M12 2l8 3v6c0 5-3.4 9.7-8 11-4.6-1.3-8-6-8-11V5l8-3z",
  bell: "M12 22a2 2 0 0 0 2-2h-4a2 2 0 0 0 2 2zm6-6V11a6 6 0 0 0-5-5.9V4a1 1 0 1 0-2 0v1.1A6 6 0 0 0 6 11v5l-2 2v1h16v-1l-2-2z",
};

export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
      <path d={paths[name] ?? paths.overview} />
    </svg>
  );
}
