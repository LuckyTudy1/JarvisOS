import { FormEvent, useMemo, useState } from "react";
import { api } from "../api";
import { useAction, useApi, useSession, useToast } from "../hooks";
import { Badge, Button, Card, Empty, ErrorNote, Field, Loading, Modal, Note, PageHeader, ReauthDialog, Toggle } from "../components/ui";

interface Integration {
  name: string;
  label: string;
  configured: boolean;
  [k: string]: unknown;
}

interface OAuthProvider {
  provider: string;
  label: string;
  client_configured: boolean;
  connected: boolean;
  scopes: string;
  redirect_uri: string;
  revoke_page: string;
}

interface Entity {
  entity_id: string;
  name: string;
  state: string;
  allowed: boolean;
  blocked: boolean;
}

export default function Integrations() {
  const data = useApi<{ integrations: Integration[]; oauth: OAuthProvider[] }>("/integrations", { topics: ["integration.", "oauth."] });
  const { can } = useSession();
  const manage = can("integrations.manage");
  const by = useMemo(() => Object.fromEntries((data.data?.integrations ?? []).map((i) => [i.name, i])), [data.data]);
  if (!data.data) return data.error ? <ErrorNote error={data.error} /> : <Loading />;

  return (
    <>
      <PageHeader
        title="Integrations"
        subtitle="Everything here is optional and uses official sign-in methods with your own accounts. Credentials are stored encrypted on this machine."
      />
      <div className="grid grid-2">
        <HomeAssistant info={by.homeassistant} manage={manage} reload={data.reload} />
        <Calendars info={by.calendar} manage={manage} reload={data.reload} />
        <Email info={by.email} manage={manage} reload={data.reload} />
        <Computers info={by.companion} manage={manage} reload={data.reload} />
        <Spotify info={by.spotify} oauth={data.data.oauth.find((o) => o.provider === "spotify")} />
        <Card title="Accounts (OAuth)" className="span-all" subtitle="Google and Microsoft give calendar and mail access; Spotify gives playback control. You create the app in each provider's developer console.">
          <div className="grid grid-3">
            {data.data.oauth.map((o) => (
              <OAuthCard key={o.provider} p={o} manage={manage} reload={data.reload} />
            ))}
          </div>
        </Card>
      </div>
    </>
  );
}

function Status({ ok, label }: { ok: boolean; label?: string }) {
  return <Badge tone={ok ? "ok" : "dim"}>{label ?? (ok ? "connected" : "not set up")}</Badge>;
}

function HomeAssistant({ info, manage, reload }: { info?: Integration; manage: boolean; reload: () => Promise<void> }) {
  const [url, setUrl] = useState(String(info?.url ?? "http://homeassistant.local:8123"));
  const [token, setToken] = useState("");
  const [verify, setVerify] = useState(true);
  const [showEntities, setShowEntities] = useState(false);
  const { run, busy } = useAction();
  const toast = useToast();
  const save = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.put<{ ok: boolean; message?: string }>("/integrations/homeassistant", { url, token: token || null, verify_tls: verify }));
    if (r) {
      setToken("");
      await reload();
      toast(r.ok ? "Home Assistant connected" : `Saved, but the test failed: ${r.message ?? "no answer"}`, r.ok ? "ok" : "error");
    }
  };
  return (
    <Card title="Home Assistant" actions={<Status ok={!!info?.configured} />} subtitle="Controls only the devices you allow. Locks, alarms and sirens can never be controlled by voice or AI.">
      {manage && (
        <form className="stack" onSubmit={save}>
          <Field label="Address">
            <input value={url} onChange={(e) => setUrl(e.target.value)} />
          </Field>
          <Field label="Long-lived access token" hint="Home Assistant → your profile → Security → Long-lived access tokens. Leave blank to keep the saved one.">
            <input type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" />
          </Field>
          <Toggle checked={verify} onChange={setVerify} label="Verify the TLS certificate" />
          <div className="row gap">
            <Button type="submit" variant="primary" disabled={busy}>
              Save and test
            </Button>
            {info?.configured && (
              <Button onClick={() => setShowEntities(true)}>Choose devices ({String(info.allowed_entities ?? 0)} allowed)</Button>
            )}
          </div>
        </form>
      )}
      {showEntities && <EntityPicker onClose={() => setShowEntities(false)} onSaved={reload} />}
    </Card>
  );
}

function EntityPicker(props: { onClose: () => void; onSaved: () => Promise<void> }) {
  const data = useApi<{ entities: Entity[]; blocked_domains: string[] }>("/integrations/homeassistant/entities");
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [filter, setFilter] = useState("");
  const [confirming, setConfirming] = useState(false);
  const { run } = useAction();
  const chosen = selected ?? new Set((data.data?.entities ?? []).filter((e) => e.allowed).map((e) => e.entity_id));
  const list = (data.data?.entities ?? []).filter((e) => !filter || `${e.entity_id} ${e.name}`.toLowerCase().includes(filter.toLowerCase()));
  const toggle = (id: string) => {
    const next = new Set(chosen);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };
  return (
    <Modal
      title="Devices Jarvis may control"
      wide
      onClose={props.onClose}
      footer={
        <>
          <Button variant="ghost" onClick={props.onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => setConfirming(true)}>
            Save ({chosen.size})
          </Button>
        </>
      }
    >
      <ErrorNote error={data.error} />
      {!data.data ? (
        <Loading />
      ) : (
        <div className="stack">
          <Note>
            Only ticked devices can be switched by voice, routines or Claude. Blocked types ({data.data.blocked_domains.join(", ")}, plus locks, alarm
            panels and sirens) can't be ticked.
          </Note>
          <input placeholder="Filter…" value={filter} onChange={(e) => setFilter(e.target.value)} />
          <div className="table-wrap" style={{ maxHeight: 420 }}>
            <table>
              <tbody>
                {list.map((e) => (
                  <tr key={e.entity_id}>
                    <td style={{ width: 30 }}>
                      <input type="checkbox" disabled={e.blocked} checked={chosen.has(e.entity_id)} onChange={() => toggle(e.entity_id)} aria-label={e.name} />
                    </td>
                    <td>
                      <div>{e.name}</div>
                      <div className="mono muted">{e.entity_id}</div>
                    </td>
                    <td>{e.blocked ? <Badge tone="bad">blocked for safety</Badge> : <Badge>{e.state}</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {confirming && (
        <ReauthDialog
          title="Confirm device permissions"
          description={`Allow voice, routines and Claude to control ${chosen.size} device(s).`}
          onClose={() => setConfirming(false)}
          onConfirm={async (cred) => {
            const r = await run(() => api.put("/integrations/homeassistant/allowed", { allowed_entities: [...chosen], ...cred }), "Allowed devices saved");
            if (!r) return false;
            await props.onSaved();
            props.onClose();
          }}
        />
      )}
    </Modal>
  );
}

function Calendars({ info, manage, reload }: { info?: Integration; manage: boolean; reload: () => Promise<void> }) {
  const { can } = useSession();
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [agenda, setAgenda] = useState<{ speech: string; errors: string[] } | null>(null);
  const { run, busy } = useAction();
  const sources = (info?.sources as string[]) ?? [];
  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (await run(() => api.post("/integrations/calendar/ics", { name, url }), "Calendar added")) {
      setName("");
      setUrl("");
      await reload();
    }
  };
  return (
    <Card title="Calendars" actions={<Status ok={!!info?.configured} />} subtitle="Read-only. Household members without calendar permission are never read your events.">
      <div className="stack">
        <div className="row gap wrap">
          {sources.length === 0 && <span className="muted">No calendars yet.</span>}
          {sources.map((s) => (
            <span key={s} className="chip">
              {s}
              {manage && s.startsWith("ics:") && (
                <button
                  type="button"
                  style={{ background: "none", border: 0, color: "inherit", cursor: "pointer" }}
                  aria-label={`Remove ${s}`}
                  onClick={() => void run(() => api.del(`/integrations/calendar/ics/${encodeURIComponent(s.slice(4))}`), "Removed").then(reload)}
                >
                  ✕
                </button>
              )}
            </span>
          ))}
        </div>
        {manage && (
          <form className="row gap wrap" onSubmit={add}>
            <input style={{ width: 140 }} value={name} onChange={(e) => setName(e.target.value)} placeholder="Name (Family)" pattern="[A-Za-z0-9 _\-]+" />
            <input className="grow" style={{ minWidth: 200 }} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Secret iCal address (https://…/basic.ics)" />
            <Button type="submit" disabled={busy || !name || !url}>
              Add iCal
            </Button>
          </form>
        )}
        <p className="muted small">Google and Microsoft calendars appear here once those accounts are connected below.</p>
        {can("calendar.read") && info?.configured && (
          <div>
            <Button small onClick={() => void run(() => api.get<{ speech: string; errors: string[] }>("/integrations/calendar/agenda")).then((r) => r && setAgenda(r))}>
              Preview today
            </Button>
            {agenda && <p className="mt">{agenda.speech}</p>}
          </div>
        )}
      </div>
    </Card>
  );
}

function Email({ info, manage, reload }: { info?: Integration; manage: boolean; reload: () => Promise<void> }) {
  const [auth, setAuth] = useState(String(info?.auth ?? "password"));
  const [address, setAddress] = useState(String(info?.account ?? ""));
  const [password, setPassword] = useState("");
  const [imap, setImap] = useState("");
  const [smtp, setSmtp] = useState("");
  const { run, busy } = useAction();
  const save = async (e: FormEvent) => {
    e.preventDefault();
    const body: Record<string, unknown> = { auth, address, password: password || null };
    if (imap) body.imap_host = imap;
    if (smtp) body.smtp_host = smtp;
    if (await run(() => api.put("/integrations/email", body), "Email saved")) {
      setPassword("");
      await reload();
    }
  };
  return (
    <Card
      title="Email"
      actions={<Status ok={!!info?.configured} />}
      subtitle="Jarvis reads only senders and subjects, never message bodies. Every email it drafts waits for your approval before it is sent."
    >
      {manage ? (
        <form className="stack" onSubmit={save}>
          <div className="form-grid">
            <Field label="Sign-in">
              <select value={auth} onChange={(e) => setAuth(e.target.value)}>
                <option value="password">App password (IMAP/SMTP)</option>
                <option value="google">Google account (OAuth)</option>
                <option value="microsoft">Microsoft account (OAuth)</option>
              </select>
            </Field>
            <Field label="Address">
              <input type="email" value={address} onChange={(e) => setAddress(e.target.value)} />
            </Field>
            {auth === "password" && (
              <>
                <Field label="App password" hint="Create one in your mail provider's security settings. Never your main password.">
                  <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="off" />
                </Field>
                <Field label="IMAP server (optional)">
                  <input value={imap} onChange={(e) => setImap(e.target.value)} placeholder="imap.example.com" />
                </Field>
                <Field label="SMTP server (optional)">
                  <input value={smtp} onChange={(e) => setSmtp(e.target.value)} placeholder="smtp.example.com" />
                </Field>
              </>
            )}
          </div>
          <Button type="submit" variant="primary" disabled={busy || !address}>
            Save
          </Button>
        </form>
      ) : (
        <p className="muted">{info?.configured ? `Connected as ${String(info.account)}` : "Not set up."}</p>
      )}
      {manage && <EmailContacts />}
    </Card>
  );
}

function EmailContacts() {
  const contacts = useApi<{ contacts: Record<string, string> }>("/integrations/email/contacts");
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const { run, busy } = useAction();
  const list = Object.entries(contacts.data?.contacts ?? {}).sort(([a], [b]) => a.localeCompare(b));
  const save = async (next: Record<string, string>, done: string) => {
    if (await run(() => api.put("/integrations/email/contacts", { contacts: next }), done)) await contacts.reload();
  };
  const add = async (e: FormEvent) => {
    e.preventDefault();
    await save({ ...(contacts.data?.contacts ?? {}), [name.trim().toLowerCase()]: address.trim() }, "Contact saved");
    setName("");
    setAddress("");
  };
  return (
    <div className="stack mt">
      <h3 className="small">Contacts</h3>
      <p className="muted small">
        Names you can use by voice: “Jarvis, send an email to mum saying I'll be late”. The email is only drafted; it waits for approval before
        it is sent.
      </p>
      {contacts.error ? (
        <ErrorNote error={contacts.error} />
      ) : list.length === 0 ? (
        <p className="muted small">No contacts yet.</p>
      ) : (
        <div className="list">
          {list.map(([n, a]) => (
            <div key={n} className="row gap">
              <b>{n}</b>
              <span className="mono small grow">{a}</span>
              <Button
                small
                variant="ghost"
                disabled={busy}
                onClick={() => {
                  const next = { ...(contacts.data?.contacts ?? {}) };
                  delete next[n];
                  void save(next, "Contact removed");
                }}
              >
                Remove
              </Button>
            </div>
          ))}
        </div>
      )}
      <form className="row gap wrap" onSubmit={add}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name (mum)" aria-label="Contact name" maxLength={40} />
        <input type="email" className="grow" value={address} onChange={(e) => setAddress(e.target.value)} placeholder="mum@example.com" aria-label="Contact email address" />
        <Button type="submit" disabled={busy || !name.trim() || !address.trim()}>
          Add contact
        </Button>
      </form>
    </div>
  );
}

function Computers({ info, manage, reload }: { info?: Integration; manage: boolean; reload: () => Promise<void> }) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("http://");
  const [secret, setSecret] = useState("");
  const { run, busy } = useAction();
  const computers = (info?.computers as { name: string; url: string }[]) ?? [];
  const paired = new Set((info?.paired as string[]) ?? []);
  const toast = useToast();
  const pair = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.post<{ ok: boolean; message?: string }>("/integrations/companions", { name, url, secret }));
    if (r) {
      setSecret("");
      await reload();
      toast(r.ok ? `Paired with ${name}` : `Saved, but ${name} didn't answer: ${r.message ?? "check the address"}`, r.ok ? "ok" : "error");
      if (r.ok) setName("");
    }
  };
  return (
    <Card
      title="Paired computers"
      actions={<Status ok={!!info?.configured} />}
      subtitle="The JARVIS companion app on your PC accepts only signed requests for a fixed list of actions: open an allow-listed app, lock the screen, read basic stats. It never runs arbitrary commands."
    >
      <div className="list">
        {computers.map((c) => (
          <div className="list-item" key={c.name}>
            <div className="grow">
              <div>{c.name}</div>
              <div className="mono muted small">{c.url}</div>
            </div>
            <Badge tone={paired.has(c.name) ? "ok" : "warn"}>{paired.has(c.name) ? "paired" : "no secret"}</Badge>
            {manage && (
              <Button small variant="ghost" onClick={() => void run(() => api.del(`/integrations/companions/${encodeURIComponent(c.name)}`), "Unpaired").then(reload)}>
                Unpair
              </Button>
            )}
          </div>
        ))}
      </div>
      {manage && (
        <form className="form-grid mt" onSubmit={pair}>
          <Field label="Name">
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Study PC" />
          </Field>
          <Field label="Companion address">
            <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://192.168.1.20:8790" />
          </Field>
          <Field label="Pairing secret" hint="Shown by jarvis-companion when it first starts.">
            <input type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="off" />
          </Field>
          <div className="row">
            <Button type="submit" variant="primary" disabled={busy || !name || secret.length < 16}>
              Pair
            </Button>
          </div>
        </form>
      )}
    </Card>
  );
}

function Spotify({ info, oauth }: { info?: Integration; oauth?: OAuthProvider }) {
  return (
    <Card title="Music" actions={<Status ok={!!oauth?.connected} label={oauth?.connected ? "Spotify linked" : "Spotify not linked"} />}>
      <div className="stack">
        <p>
          Free sources always work: your own music files, internet radio (BBC and others) and podcasts. Ask “Jarvis, play Radio 4” or “play some
          jazz from my music”.
        </p>
        <Note tone="warn">{String(info?.note ?? "Spotify control needs Spotify Premium.")} Spotify audio can't be streamed through JARVIS itself.</Note>
        <p className="muted small">Link Spotify under Accounts below, then say “play Radiohead on Spotify”.</p>
      </div>
    </Card>
  );
}

function OAuthCard({ p, manage, reload }: { p: OAuthProvider; manage: boolean; reload: () => Promise<void> }) {
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [pasted, setPasted] = useState("");
  const [started, setStarted] = useState(false);
  const { run, busy } = useAction();
  const saveClient = async (e: FormEvent) => {
    e.preventDefault();
    if (await run(() => api.put(`/oauth/${p.provider}/client`, { client_id: clientId, client_secret: clientSecret || null }), "App details saved")) {
      setClientSecret("");
      await reload();
    }
  };
  const connect = async () => {
    const r = await run(() => api.post<{ authorize_url: string }>(`/oauth/${p.provider}/start`));
    if (r) {
      window.open(r.authorize_url, "_blank", "noopener");
      setStarted(true);
    }
  };
  return (
    <div className="builder-block stack">
      <div className="row between">
        <h3>{p.label}</h3>
        <Status ok={p.connected} />
      </div>
      {manage && !p.connected && (
        <form className="stack" onSubmit={saveClient}>
          <Field label="Client ID">
            <input value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder={p.client_configured ? "(saved)" : ""} />
          </Field>
          <Field label="Client secret (if the provider gives one)">
            <input type="password" value={clientSecret} onChange={(e) => setClientSecret(e.target.value)} autoComplete="off" />
          </Field>
          <Button type="submit" small disabled={busy || clientId.length < 4}>
            Save app details
          </Button>
          <p className="muted small">
            Redirect URI to register: <code>{p.redirect_uri}</code>
          </p>
        </form>
      )}
      {manage && p.client_configured && !p.connected && (
        <div className="stack">
          <Button variant="primary" small onClick={() => void connect()}>
            Connect {p.label}
          </Button>
          {started && (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault();
                void run(() => api.post("/oauth/complete", { url: pasted }), "Connected").then(reload);
              }}
            >
              <p className="muted small">If the sign-in page ends on an address that doesn't load (because you're not on the JARVIS machine), paste that whole address here:</p>
              <input value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder="http://127.0.0.1:8780/api/v1/oauth/callback?code=…" />
              <Button type="submit" small disabled={!pasted}>
                Finish
              </Button>
            </form>
          )}
        </div>
      )}
      {p.connected && (
        <div className="stack">
          {p.scopes && <p className="muted small">Access: {p.scopes}</p>}
          {manage && (
            <Button small variant="danger" onClick={() => void run(() => api.del(`/oauth/${p.provider}`), "Disconnected on this machine").then(reload)}>
              Disconnect
            </Button>
          )}
          <p className="muted small">
            Disconnecting deletes the tokens here. To revoke JARVIS's access at {p.label} too, visit{" "}
            <a href={p.revoke_page} target="_blank" rel="noreferrer">
              {p.label}'s app permissions
            </a>
            .
          </p>
        </div>
      )}
      {!manage && !p.connected && <Empty>Not connected.</Empty>}
    </div>
  );
}
