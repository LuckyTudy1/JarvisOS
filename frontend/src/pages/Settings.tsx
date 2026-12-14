import { FormEvent, useState } from "react";
import { api, isSensitiveConfig, Reauth, setConfig, User } from "../api";
import { fmtTime, useAction, useApi, useSession } from "../hooks";
import {
  Badge,
  Button,
  Card,
  Confirm,
  Empty,
  ErrorNote,
  Field,
  Json,
  KeyValue,
  Loading,
  Modal,
  Note,
  PageHeader,
  ReauthDialog,
  Tabs,
  Toggle,
} from "../components/ui";

type Tab = "general" | "account" | "users" | "privacy" | "security" | "secrets" | "advanced";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Config = Record<string, any>;

const ROLES: { id: string; label: string; detail: string }[] = [
  { id: "owner", label: "Owner", detail: "Everything, including approvals, updates and other owners." },
  { id: "admin", label: "Admin", detail: "Manages devices, routines, plugins and users, but not owners." },
  { id: "member", label: "Member", detail: "Uses JARVIS and makes routines. Hears the linked calendar and email only if you allow it. Can't change security." },
  { id: "child", label: "Child", detail: "Voice, timers, music and allowed devices. No email, terminal or settings." },
  { id: "guest", label: "Guest", detail: "Basic voice requests only." },
];

export default function Settings() {
  const { can } = useSession();
  const [tab, setTab] = useState<Tab>("general");
  const tabs: { id: Tab; label: string; show: boolean }[] = [
    { id: "general", label: "General", show: can("config.read") },
    { id: "account", label: "My account", show: true },
    { id: "users", label: "Household", show: can("users.manage") },
    { id: "privacy", label: "Privacy & data", show: true },
    { id: "security", label: "Security", show: can("config.read") },
    { id: "secrets", label: "Credentials", show: can("secrets.manage") },
    { id: "advanced", label: "Advanced", show: can("config.read") },
  ];
  const visible = tabs.filter((t) => t.show);
  const current = visible.some((t) => t.id === tab) ? tab : visible[0].id;
  return (
    <>
      <PageHeader title="Settings" />
      <Tabs tabs={visible.map(({ id, label }) => ({ id, label }))} value={current} onChange={setTab} />
      <div className="mt">
        {current === "general" && <General />}
        {current === "account" && <Account />}
        {current === "users" && <Users />}
        {current === "privacy" && <Privacy />}
        {current === "security" && <Security />}
        {current === "secrets" && <Secrets />}
        {current === "advanced" && <Advanced />}
      </div>
    </>
  );
}

/** Saves one setting; sensitive ones first ask for the password or PIN. */
function useConfigSetter(reload: () => Promise<void>) {
  const { run } = useAction();
  const [pending, setPending] = useState<{ path: string; value: unknown; label: string; description?: string } | null>(null);
  const save = (path: string, value: unknown, label = path, description?: string) => {
    if (isSensitiveConfig(path)) setPending({ path, value, label, description });
    else void run(() => setConfig(path, value), "Saved").then(reload);
  };
  const dialog = pending && (
    <ReauthDialog
      title="Confirm security change"
      description={pending.description ?? `Change ${pending.label} to ${JSON.stringify(pending.value)}.`}
      confirmLabel="Save"
      onClose={() => setPending(null)}
      onConfirm={async (cred: Reauth) => {
        const r = await run(() => setConfig(pending.path, pending.value, cred), "Saved");
        await reload();
        if (!r) return false;
      }}
    />
  );
  return { save, dialog };
}

// ---------------------------------------------------------------- general
function General() {
  const { can } = useSession();
  const cfg = useApi<Config>("/config", { topics: ["config."] });
  const { save, dialog } = useConfigSetter(cfg.reload);
  const edit = can("config.write");
  if (!cfg.data) return <>{cfg.error ? <ErrorNote error={cfg.error} /> : <Loading />}</>;
  const g = cfg.data.general;
  return (
    <div className="grid grid-2">
      <Card title="Assistant">
        <div className="stack">
          <TextSetting label="Name" value={g.assistant_name} disabled={!edit} onSave={(v) => save("general.assistant_name", v)} hint="How JARVIS refers to itself. The wake word is set on the Voice page." />
          <KeyValue
            items={[
              ["Language", g.language],
              ["Currency", g.currency],
            ]}
          />
          <Field label="Units">
            <select value={g.units} disabled={!edit} onChange={(e) => save("general.units", e.target.value)}>
              <option value="metric">Metric (°C, km, kg)</option>
              <option value="imperial">Imperial (°F, miles, lb)</option>
            </select>
          </Field>
          <TextSetting label="Time zone" value={g.timezone} disabled={!edit} onSave={(v) => save("general.timezone", v)} hint="An IANA name such as Europe/London. Daylight saving is handled automatically." />
        </div>
      </Card>
      <Card title="Location" subtitle="Used for weather, sunrise and sunset, and finding radio stations. The weather service gets the town (or the coordinates, if you give them), the radio directory gets the country, and Claude is told the town when you ask it something.">
        <div className="stack">
          <TextSetting label="Town or city" value={g.location.name} disabled={!edit} onSave={(v) => save("general.location.name", v)} />
          <TextSetting label="Country code" value={g.location.country_code} disabled={!edit} onSave={(v) => save("general.location.country_code", v.toUpperCase())} />
          <div className="row gap">
            <TextSetting
              label="Latitude"
              value={g.location.latitude ?? ""}
              disabled={!edit}
              onSave={(v) => save("general.location.latitude", v === "" ? null : Number(v))}
            />
            <TextSetting
              label="Longitude"
              value={g.location.longitude ?? ""}
              disabled={!edit}
              onSave={(v) => save("general.location.longitude", v === "" ? null : Number(v))}
            />
          </div>
          <p className="muted small">Leave the coordinates empty to look them up from the town name.</p>
        </div>
      </Card>
      {dialog}
    </div>
  );
}

function TextSetting(props: { label: string; value: string | number; onSave: (v: string) => void; disabled?: boolean; hint?: string }) {
  const [v, setV] = useState<string | null>(null);
  const shown = v ?? String(props.value ?? "");
  const dirty = v !== null && v !== String(props.value ?? "");
  return (
    <Field label={props.label} hint={props.hint}>
      <form
        className="row gap"
        onSubmit={(e) => {
          e.preventDefault();
          if (dirty) props.onSave(shown.trim());
          setV(null);
        }}
      >
        <input value={shown} onChange={(e) => setV(e.target.value)} disabled={props.disabled} />
        {dirty && (
          <Button small type="submit">
            Save
          </Button>
        )}
      </form>
    </Field>
  );
}

// ---------------------------------------------------------------- my account
interface ApiToken {
  id: number;
  name: string;
  created_at: string;
  last_used: string | null;
  expires_at: string | null;
}

function Account() {
  const { me } = useSession();
  const { run, busy } = useAction();
  const tokens = useApi<ApiToken[]>("/tokens");
  const [pw, setPw] = useState({ current: "", next: "", again: "" });
  const [pin, setPin] = useState({ current: "", next: "" });
  const [tokenName, setTokenName] = useState("");
  const [newToken, setNewToken] = useState<string | null>(null);
  const [name, setName] = useState<string | null>(null);
  const uid = me.user_id;
  if (uid == null) return <Note>This session isn't a household user (it's a device or API token), so there's no account to manage.</Note>;

  const changePassword = async (e: FormEvent) => {
    e.preventDefault();
    if (pw.next !== pw.again) return;
    await run(() => api.patch(`/users/${uid}`, { password: pw.next, confirm_password: pw.current }), "Password changed. Sign in again.");
  };
  const changePin = async (e: FormEvent) => {
    e.preventDefault();
    const cred = /^\d+$/.test(pin.current) && me.user?.has_pin ? { confirm_pin: pin.current } : { confirm_password: pin.current };
    const r = await run(() => api.patch(`/users/${uid}`, { pin: pin.next, ...cred }), "PIN saved. Sign in again.");
    if (r) setPin({ current: "", next: "" });
  };
  const createToken = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.post<{ token: string }>("/tokens", { name: tokenName, days: 365 }));
    if (r) {
      setNewToken(r.token);
      setTokenName("");
      await tokens.reload();
    }
  };

  return (
    <div className="grid grid-2">
      <Card title="Profile">
        <div className="stack">
          <KeyValue
            items={[
              ["Username", me.username],
              ["Role", <Badge tone="info">{me.role}</Badge>],
            ]}
          />
          <Field label="Display name">
            <form
              className="row gap"
              onSubmit={(e) => {
                e.preventDefault();
                void run(() => api.patch(`/users/${uid}`, { display_name: name }), "Saved").then(() => setName(null));
              }}
            >
              <input value={name ?? me.user?.display_name ?? ""} onChange={(e) => setName(e.target.value)} />
              {name !== null && (
                <Button small type="submit">
                  Save
                </Button>
              )}
            </form>
          </Field>
        </div>
      </Card>
      <Card title="Password" subtitle="Changing it signs you out everywhere.">
        <form className="stack" onSubmit={changePassword}>
          <Field label="Current password">
            <input type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
          </Field>
          <Field label="New password" hint="At least 10 characters, mixing upper and lower case, with a digit.">
            <input type="password" autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
          </Field>
          <Field label="New password again">
            <input type="password" autoComplete="new-password" value={pw.again} onChange={(e) => setPw({ ...pw, again: e.target.value })} />
          </Field>
          {pw.again && pw.next !== pw.again && <Note tone="warn">The new passwords don't match.</Note>}
          <div>
            <Button type="submit" variant="primary" disabled={busy || !pw.current || !pw.next || pw.next !== pw.again}>
              Change password
            </Button>
          </div>
        </form>
      </Card>
      <Card title="PIN" subtitle="A 4–8 digit PIN for confirming approvals and sensitive changes quickly. It is never accepted by voice.">
        <form className="stack" onSubmit={changePin}>
          <Field label={me.user?.has_pin ? "Current PIN or password" : "Current password"}>
            <input type="password" autoComplete="off" value={pin.current} onChange={(e) => setPin({ ...pin, current: e.target.value })} />
          </Field>
          <Field label="New PIN">
            <input type="password" inputMode="numeric" autoComplete="off" value={pin.next} onChange={(e) => setPin({ ...pin, next: e.target.value })} />
          </Field>
          <div>
            <Button type="submit" disabled={busy || !pin.current || !/^\d{4,8}$/.test(pin.next)}>
              {me.user?.has_pin ? "Change PIN" : "Set PIN"}
            </Button>
          </div>
        </form>
      </Card>
      <Card title="API tokens" subtitle="For scripts and the jarvis command-line tool on other computers. A token has your permissions; revoke any you don't recognise.">
        <div className="stack">
          {tokens.data?.length ? (
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Created</th>
                  <th>Last used</th>
                  <th>Expires</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {tokens.data.map((t) => (
                  <tr key={t.id}>
                    <td>{t.name}</td>
                    <td>{fmtTime(t.created_at)}</td>
                    <td>{t.last_used ? fmtTime(t.last_used) : "never"}</td>
                    <td>{t.expires_at ? fmtTime(t.expires_at) : "never"}</td>
                    <td>
                      <Button small variant="danger" onClick={() => void run(() => api.del(`/tokens/${t.id}`), "Revoked").then(tokens.reload)}>
                        Revoke
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>No tokens.</Empty>
          )}
          <form className="row gap" onSubmit={createToken}>
            <input placeholder="What it's for, e.g. laptop CLI" value={tokenName} onChange={(e) => setTokenName(e.target.value)} aria-label="Token name" />
            <Button type="submit" disabled={busy || !tokenName}>
              Create token
            </Button>
          </form>
        </div>
      </Card>
      {newToken && (
        <Modal title="New API token" onClose={() => setNewToken(null)} footer={<Button onClick={() => setNewToken(null)}>Done</Button>}>
          <div className="stack">
            <Note tone="warn">This is the only time it is shown. Copy it now and keep it somewhere safe.</Note>
            <input readOnly value={newToken} className="mono" onFocus={(e) => e.target.select()} aria-label="Token" />
            <Button small onClick={() => void navigator.clipboard?.writeText(newToken)}>
              Copy
            </Button>
          </div>
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- household users
function Users() {
  const { me } = useSession();
  const users = useApi<User[]>("/users");
  const { run } = useAction();
  const [adding, setAdding] = useState(false);
  const [change, setChange] = useState<{ user: User; patch: Record<string, unknown>; text: string } | null>(null);
  const [removing, setRemoving] = useState<User | null>(null);
  const isOwner = me.role === "owner";
  const cfg = useApi<Config>("/config", { topics: ["config."] });
  const { save, dialog } = useConfigSetter(cfg.reload);
  const allowed: string[] = cfg.data?.security?.personal_data_users ?? [];
  const setPersonal = (u: User, on: boolean) =>
    save(
      "security.personal_data_users",
      on ? [...allowed.filter((x) => x !== u.username), u.username] : allowed.filter((x) => x !== u.username),
      `calendar and email access for ${u.username}`,
      on
        ? `Let ${u.username} read the linked calendar and email, in the Control Centre and by asking JARVIS when signed in.`
        : `Stop ${u.username} reading the linked calendar and email.`,
    );

  return (
    <>
      <Card
        title="Household"
        subtitle="Each person gets their own sign-in and role. Voice alone never proves who is speaking, so private information and sensitive actions always need a sign-in or PIN."
        actions={
          <Button small variant="primary" onClick={() => setAdding(true)}>
            Add person
          </Button>
        }
      >
        <ErrorNote error={users.error} />
        {!users.data ? (
          <Loading />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Role</th>
                <th title="The calendar and mailbox linked on the Integrations page">Calendar &amp; email</th>
                <th>PIN</th>
                <th>Since</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {users.data.map((u) => {
                const self = u.id === me.user_id;
                const locked = u.role === "owner" && !isOwner;
                return (
                  <tr key={u.id} className={u.disabled ? "dim" : ""}>
                    <td>
                      {u.display_name || u.username} <span className="muted small">@{u.username}</span> {self && <Badge tone="info">you</Badge>}
                    </td>
                    <td>
                      <select
                        value={u.role}
                        disabled={self || locked}
                        aria-label={`Role for ${u.username}`}
                        onChange={(e) => setChange({ user: u, patch: { role: e.target.value }, text: `Make ${u.username} ${e.target.value === "admin" ? "an" : "a"} ${e.target.value}.` })}
                      >
                        {ROLES.filter((r) => r.id !== "owner" || isOwner || u.role === "owner").map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.label}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      {u.role === "owner" || u.role === "admin" ? (
                        <span className="muted">yes</span>
                      ) : u.role === "member" ? (
                        <input
                          type="checkbox"
                          checked={allowed.includes(u.username)}
                          disabled={!cfg.data}
                          aria-label={`Let ${u.username} read the linked calendar and email`}
                          onChange={(e) => setPersonal(u, e.target.checked)}
                        />
                      ) : (
                        <span className="muted">no</span>
                      )}
                    </td>
                    <td>{u.has_pin ? "set" : <span className="muted">none</span>}</td>
                    <td>{fmtTime(u.created_at)}</td>
                    <td className="row gap">
                      {!self && !locked && (
                        <>
                          <Button
                            small
                            variant="ghost"
                            onClick={() =>
                              setChange({
                                user: u,
                                patch: { disabled: !u.disabled },
                                text: u.disabled ? `Let ${u.username} sign in again.` : `Stop ${u.username} signing in. Their data is kept.`,
                              })
                            }
                          >
                            {u.disabled ? "Enable" : "Disable"}
                          </Button>
                          <Button small variant="danger" onClick={() => setRemoving(u)}>
                            Remove
                          </Button>
                        </>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Roles" className="mt">
        <KeyValue items={ROLES.map((r) => [r.label, r.detail])} />
      </Card>
      {dialog}
      {adding && <AddUser isOwner={isOwner} onClose={() => setAdding(false)} onDone={users.reload} />}
      {change && (
        <ReauthDialog
          title="Change household access"
          description={change.text}
          confirmLabel="Confirm"
          onClose={() => setChange(null)}
          onConfirm={async (cred) => {
            const r = await run(
              () => api.patch(`/users/${change.user.id}`, { ...change.patch, confirm_password: cred.password, confirm_pin: cred.pin }),
              "Updated",
            );
            await users.reload();
            if (!r) return false;
          }}
        />
      )}
      {removing && (
        <ReauthDialog
          title={`Remove ${removing.username}`}
          description="Their sign-in, sessions and API tokens are deleted. Routines and memories they created stay."
          confirmLabel="Remove"
          danger
          onClose={() => setRemoving(null)}
          onConfirm={async (cred) => {
            const r = await run(() => api.del(`/users/${removing.id}`, { confirm_password: cred.password, confirm_pin: cred.pin }), "Removed");
            if (!r) return false;
            await users.reload();
          }}
        />
      )}
    </>
  );
}

function AddUser(props: { isOwner: boolean; onClose: () => void; onDone: () => Promise<void> }) {
  const { run } = useAction();
  const [f, setF] = useState({ username: "", display_name: "", role: "member", password: "", pin: "" });
  const [confirming, setConfirming] = useState(false);
  const valid = /^[a-z0-9_.-]{2,32}$/i.test(f.username) && (f.password.length >= 10 || (!f.password && /^\d{4,8}$/.test(f.pin)));
  if (confirming)
    return (
      <ReauthDialog
        title={`Add ${f.username}`}
        description={`They'll be ${f.role === "admin" ? "an" : "a"} ${f.role}.`}
        confirmLabel="Add"
        onClose={props.onClose}
        onConfirm={async (cred) => {
          const body = { ...f, password: f.password || null, pin: f.pin || null, display_name: f.display_name || null };
          const r = await run(() => api.post("/users", { ...body, confirm_password: cred.password, confirm_pin: cred.pin }), "Added");
          if (!r) return false;
          await props.onDone();
        }}
      />
    );
  return (
    <Modal
      title="Add a person"
      onClose={props.onClose}
      footer={
        <>
          <Button variant="ghost" onClick={props.onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!valid} onClick={() => setConfirming(true)}>
            Continue
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Username">
          <input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} autoComplete="off" />
        </Field>
        <Field label="Display name">
          <input value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} />
        </Field>
        <Field label="Role">
          <select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
            {ROLES.filter((r) => r.id !== "owner" || props.isOwner).map((r) => (
              <option key={r.id} value={r.id}>
                {r.label} – {r.detail}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Password" hint="At least 10 characters, mixing upper and lower case, with a digit. Children and guests can have just a PIN.">
          <input type="password" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
        </Field>
        <Field label="PIN (optional)">
          <input type="password" inputMode="numeric" autoComplete="off" value={f.pin} onChange={(e) => setF({ ...f, pin: e.target.value })} />
        </Field>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- privacy & data
interface Memory {
  id: number;
  ts: string;
  text: string;
  source: string;
}

const DELETE_CATEGORIES: { id: string; label: string }[] = [
  { id: "memories", label: "Things JARVIS was asked to remember" },
  { id: "training", label: "Voice training examples, corrections and vocabulary" },
  { id: "activity", label: "Activity history" },
  { id: "logs", label: "Stored logs" },
  { id: "schedules", label: "Timers, alarms and reminders" },
  { id: "ai_usage", label: "Claude usage records" },
];

function Privacy() {
  const { can } = useSession();
  const { run, busy } = useAction();
  const cfg = useApi<Config>(can("config.read") ? "/config" : null, { topics: ["config."] });
  const memories = useApi<Memory[]>(can("memories.manage") ? "/assistant/memories" : null);
  const [memo, setMemo] = useState("");
  const [cats, setCats] = useState<string[]>([]);
  const [deleting, setDeleting] = useState(false);
  const [password, setPassword] = useState("");
  const [exporting, setExporting] = useState(false);
  const { save, dialog } = useConfigSetter(cfg.reload);

  const exportData = async (cred: Reauth) => {
    const data = await run(() => api.post("/data/export", cred));
    if (!data) return false;
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `jarvis-export-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const p = cfg.data?.privacy;
  return (
    <div className="grid grid-2">
      <Card title="What JARVIS keeps" className="span-all">
        <ul className="stack" style={{ margin: 0, paddingLeft: 18 }}>
          <li>Voice audio is processed in memory and thrown away. It is kept only if you turn on saving training audio on the Voice page.</li>
          <li>Conversations with Claude are temporary: they're forgotten after two minutes of silence (adjustable in config), or when you say “Jarvis, forget this conversation”.</li>
          <li>When Claude is used, your question, the conversation so far and the results of any tools it calls go to Anthropic. Questions JARVIS answers locally never leave this machine. Anthropic's own retention policy applies to what it receives.</li>
          <li>Everything else (settings, routines, memories you asked for) stays on this machine.</li>
        </ul>
      </Card>
      {p && (
        <Card title="Retention">
          <div className="stack">
            <Toggle checked={p.record_activity} disabled={!can("config.write")} onChange={(v) => save("privacy.record_activity", v)} label="Keep a short activity history (no question text)" />
            <Field label="Keep activity for (days)">
              <input type="number" min={0} max={3650} defaultValue={p.activity_retention_days} disabled={!can("config.write")} onBlur={(e) => Number(e.target.value) !== p.activity_retention_days && save("privacy.activity_retention_days", Number(e.target.value))} />
            </Field>
            <Field label="Keep logs for (days)">
              <input type="number" min={1} max={3650} defaultValue={p.log_retention_days} disabled={!can("config.write")} onBlur={(e) => Number(e.target.value) !== p.log_retention_days && save("privacy.log_retention_days", Number(e.target.value))} />
            </Field>
            <Toggle checked={p.retain_training_audio} disabled={!can("config.write")} onChange={(v) => save("privacy.retain_training_audio", v)} label="Save voice training recordings" />
          </div>
        </Card>
      )}
      <Card title="Conversations">
        <p className="muted">Forget any conversation JARVIS is holding open right now{can("config.write") ? " (everyone's)" : " (yours)"}.</p>
        <Button onClick={() => void run(() => api.post<{ forgotten: number }>("/assistant/conversations/forget"), (r) => `Forgot ${r.forgotten} conversation(s)`)} disabled={busy}>
          Forget conversations
        </Button>
      </Card>
      {can("memories.manage") && (
        <Card title="Memories" subtitle="Things you've asked JARVIS to remember, such as “remember the bins go out on Tuesday”." className="span-all">
          <div className="stack">
            {memories.data?.length ? (
              <table className="table">
                <tbody>
                  {memories.data.map((m) => (
                    <tr key={m.id}>
                      <td>{m.text}</td>
                      <td className="muted small nowrap">{fmtTime(m.ts)}</td>
                      <td>
                        <Button small variant="ghost" onClick={() => void run(() => api.del(`/assistant/memories/${m.id}`), "Forgotten").then(memories.reload)}>
                          Forget
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <Empty>Nothing remembered.</Empty>
            )}
            <form
              className="row gap"
              onSubmit={(e) => {
                e.preventDefault();
                void run(() => api.post("/assistant/memories", { text: memo }), "Remembered").then(() => {
                  setMemo("");
                  void memories.reload();
                });
              }}
            >
              <input value={memo} onChange={(e) => setMemo(e.target.value)} placeholder="Add something to remember" maxLength={1000} aria-label="New memory" />
              <Button type="submit" disabled={!memo.trim()}>
                Add
              </Button>
            </form>
          </div>
        </Card>
      )}
      {can("data.export") && (
        <Card title="Export">
          <p className="muted">Download everything JARVIS stores about the household as JSON. Credentials are listed by name only.</p>
          <Button onClick={() => setExporting(true)} disabled={busy}>
            Download export…
          </Button>
        </Card>
      )}
      {exporting && (
        <ReauthDialog
          title="Export household data"
          description="The export includes everyone's memories, voice training examples and schedules. Keep the file private."
          confirmLabel="Download"
          onClose={() => setExporting(false)}
          onConfirm={exportData}
        />
      )}
      {can("data.delete") && (
        <Card title="Delete data">
          <div className="stack">
            {DELETE_CATEGORIES.map((c) => (
              <label key={c.id} className="row gap">
                <input type="checkbox" checked={cats.includes(c.id)} onChange={(e) => setCats(e.target.checked ? [...cats, c.id] : cats.filter((x) => x !== c.id))} />
                {c.label}
              </label>
            ))}
            <div>
              <Button variant="danger" disabled={!cats.length} onClick={() => setDeleting(true)}>
                Delete selected…
              </Button>
            </div>
          </div>
        </Card>
      )}
      {deleting && (
        <Confirm
          title="Delete data permanently?"
          confirmLabel="Delete"
          danger
          onClose={() => {
            setDeleting(false);
            setPassword("");
          }}
          onConfirm={async () => {
            const r = await run(() => api.post<{ note: string }>("/data/delete", { categories: cats, password }), (x) => x.note);
            setPassword("");
            if (r) setCats([]);
          }}
        >
          <div className="stack">
            <p>
              This deletes {cats.length} kind{cats.length > 1 ? "s" : ""} of data from this machine. It can't be undone, except by restoring a backup made
              earlier.
            </p>
            <Field label="Your password">
              <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            <p className="muted small">Data already sent to Anthropic or other services is governed by their own policies; JARVIS can't delete it there.</p>
          </div>
        </Confirm>
      )}
      {dialog}
    </div>
  );
}

// ---------------------------------------------------------------- security
function Security() {
  const { can, me } = useSession();
  const cfg = useApi<Config>("/config", { topics: ["config."] });
  const { save, dialog } = useConfigSetter(cfg.reload);
  const admin = can("config.write") && (me.role === "owner" || me.role === "admin");
  if (!cfg.data) return <>{cfg.error ? <ErrorNote error={cfg.error} /> : <Loading />}</>;
  const s = cfg.data.security;
  const srv = cfg.data.server;
  const d = cfg.data.devices;
  const num = (path: string, label: string, value: number, min: number, max: number, hint?: string) => (
    <Field label={label} hint={hint}>
      <input
        type="number"
        min={min}
        max={max}
        defaultValue={value}
        key={value}
        disabled={!admin}
        onBlur={(e) => Number(e.target.value) !== value && save(path, Number(e.target.value), label.toLowerCase())}
      />
    </Field>
  );
  return (
    <div className="grid grid-2">
      {!admin && <Note>Only owners and admins can change these.</Note>}
      <Card title="Sign-in and approvals" subtitle="Changes here need your password or PIN.">
        <div className="stack">
          {num("security.session_ttl_minutes", "Stay signed in for (minutes)", s.session_ttl_minutes, 5, 43200)}
          {num("security.login_attempts_per_minute", "Sign-in attempts per minute", s.login_attempts_per_minute, 1, 100)}
          {num("security.api_requests_per_second", "API requests per second, per client", s.api_requests_per_second, 1, 1000)}
          {num("security.approval_ttl_seconds", "Approvals expire after (seconds)", s.approval_ttl_seconds, 30, 3600)}
          <Note tone="info">Sending email, installing plugins or updates, restoring backups and changing permissions always need an approval. That can't be switched off.</Note>
        </div>
      </Card>
      <Card title="Voice and private information">
        <div className="stack">
          <Toggle
            checked={s.voice_personal_data}
            disabled={!admin}
            onChange={(v) => save("security.voice_personal_data", v, "reading calendar and email by voice")}
            label="Let anyone near a speaker hear calendar and email summaries"
          />
          <p className="muted small">
            Off by default. JARVIS can't tell who is speaking, so with this on, guests and children can hear private information. Sending email by voice
            always needs an approval in the Control Centre either way.
          </p>
        </div>
      </Card>
      <Card title="Device links" subtitle="Echo Dots and jarvis-device microphones. Changes need your password or PIN.">
        <div className="stack">
          <Toggle
            checked={d.require_approval}
            disabled={!admin}
            onChange={(v) => save("devices.require_approval", v, "approving new devices")}
            label="New devices wait for approval before JARVIS listens to them"
          />
          <Toggle
            checked={d.require_token}
            disabled={!admin}
            onChange={(v) => save("devices.require_token", v, "requiring device tokens")}
            label="Devices must present the link token issued to them"
          />
          <p className="muted small">
            Issue a token on the Devices page and give it to the device before you turn this on, or the device will be refused. A device that has used its
            token once is always refused without it.
          </p>
          <Field label="Where an Echo Dot listens for “Jarvis”">
            <select
              value={d.echo_listening}
              disabled={!admin}
              onChange={(e) => save("devices.echo_listening", e.target.value, "where Echo Dots listen for the wake word")}
            >
              <option value="private">On the Dot: it sends nothing until it hears “Jarvis” (recommended)</option>
              <option value="stream">On this computer: the Dot sends its microphone to JARVIS all the time</option>
            </select>
          </Field>
          <p className="muted small">
            On the Dot needs the wake-word files that EchoMuse's setup installs. A Dot without them only answers its action button; it never falls back to
            sending audio all the time. A connected Dot reconnects to apply a change. jarvis-device microphones always send their audio to JARVIS.
          </p>
        </div>
      </Card>
      <Card title="Network" subtitle="Set in config.yaml or by environment variables; shown here for reference.">
        <KeyValue
          items={[
            ["Listening on", `${srv.host}:${srv.port}`],
            ["Allowed networks", srv.allow_networks.join(", ")],
            ["mDNS name", srv.mdns ? `${srv.hostname}.local` : "off"],
          ]}
        />
        <p className="muted small mt">
          The Control Centre and API refuse connections from outside these networks. Don't forward a router port to JARVIS; use a VPN such as WireGuard
          or Tailscale for remote access.
        </p>
      </Card>
      {dialog}
    </div>
  );
}

// ---------------------------------------------------------------- credentials
function Secrets() {
  const { run } = useAction();
  const secrets = useApi<{ names: string[] }>("/secrets", { topics: ["secrets."] });
  const [removing, setRemoving] = useState<string | null>(null);
  const [rotating, setRotating] = useState(false);
  return (
    <>
      <Card
        title="Stored credentials"
        subtitle="Encrypted on disk with a key kept separately (data/secret.key, readable only by JARVIS). Values are never shown or sent to the browser. Add them from the page for each service."
        actions={
          <Button small onClick={() => setRotating(true)}>
            Rotate encryption key…
          </Button>
        }
      >
        <ErrorNote error={secrets.error} />
        {!secrets.data ? (
          <Loading />
        ) : secrets.data.names.length === 0 ? (
          <Empty>No credentials stored.</Empty>
        ) : (
          <table className="table">
            <tbody>
              {secrets.data.names.map((n) => (
                <tr key={n}>
                  <td className="mono">{n}</td>
                  <td>
                    <Button small variant="danger" onClick={() => setRemoving(n)}>
                      Delete
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {removing && (
        <Confirm
          title={`Delete ${removing}?`}
          confirmLabel="Delete"
          danger
          onClose={() => setRemoving(null)}
          onConfirm={async () => {
            await run(() => api.del(`/secrets/${encodeURIComponent(removing)}`), "Deleted");
            await secrets.reload();
          }}
        >
          <p>The service that uses it stops working until you add it again. Revoke it with the provider too if it might have leaked.</p>
        </Confirm>
      )}
      {rotating && (
        <Confirm
          title="Rotate the encryption key?"
          confirmLabel="Rotate"
          onClose={() => setRotating(false)}
          onConfirm={async () => {
            await run(() => api.post("/secrets/rotate-key"), "Key rotated");
          }}
        >
          <p>All credentials are re-encrypted with a new key. Backups made before now still need the old key, which is inside those backups.</p>
        </Confirm>
      )}
    </>
  );
}

// ---------------------------------------------------------------- advanced
function Advanced() {
  const cfg = useApi<Config>("/config", { topics: ["config."] });
  return (
    <Card title="Full configuration" subtitle="Read-only. Values changed from the defaults are saved in data/config.yaml; credentials are never part of it.">
      <ErrorNote error={cfg.error} />
      {cfg.data ? <Json value={cfg.data} /> : <Loading />}
    </Card>
  );
}
