import { useState } from "react";
import { api, setConfig } from "../api";
import { fmtBytes, fmtTime, useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Confirm, Empty, ErrorNote, Field, KeyValue, Loading, Note, PageHeader, ReauthDialog, Toggle } from "../components/ui";

interface Backup {
  name: string;
  size: number;
  created: string | null;
  reason: string | null;
  version: string | null;
  schema: number | null;
  error: string | null;
}

interface HistoryRow {
  id: number;
  ts: string;
  from_version: string | null;
  to_version: string | null;
  action: string;
  status: string;
  notes: string | null;
}

interface UpdateStatus {
  version: string;
  running_release: string | null;
  active_release: string | null;
  deployment: string;
  can_install: boolean;
  channel: string;
  source: string | null;
  auto_check: boolean;
  trusted_keys: string[];
  last_check: { checked_at?: string; available?: boolean; latest?: { version: string; notes?: string } | null; error?: string } | null;
  state: {
    current?: string | null;
    previous?: string | null;
    pending?: boolean;
    boot_attempts?: number;
    rolled_back_from?: string | null;
    rolled_back_at?: number | null;
    failed_releases?: string[];
  };
  installed: { version: string; created?: string | null; channel?: string | null }[];
  busy: boolean;
  history: HistoryRow[];
  backups: Backup[];
  firmware: string;
  restart_pending: boolean;
}

interface CheckResult {
  available: boolean;
  latest: { version: string; notes?: string; size?: number; min_upgrade_from?: string } | null;
  current: string;
  compatible?: boolean;
  problems?: string[];
  failed_here?: string[];
}

const DEPLOYMENT_TEXT: Record<string, string> = {
  launcher: "Managed by jarvis-launch: updates install side by side and roll back automatically if the new version fails to start three times.",
  direct: "Running straight from a source checkout. Updates can be verified and installed, but switch over only when JARVIS is started through jarvis-launch.",
  docker: "Running in a container. Update by pulling a new image; in-place installs are disabled.",
};

export default function Updates() {
  const { can } = useSession();
  const st = useApi<UpdateStatus>("/updates", { topics: ["update.", "backup."] });
  const [check, setCheck] = useState<CheckResult | null>(null);
  const [restoring, setRestoring] = useState<Backup | null>(null);
  const [rollingBack, setRollingBack] = useState(false);
  const [source, setSource] = useState<string | null>(null);
  const [savingSource, setSavingSource] = useState(false);
  const { run, busy } = useAction();
  const manage = can("updates.manage");
  const s = st.data;

  const doCheck = async () => {
    const r = await run(() => api.post<CheckResult>("/updates/check"));
    if (r) setCheck(r);
    await st.reload();
  };

  return (
    <>
      <PageHeader
        title="Updates & backups"
        subtitle="Updates are signed. JARVIS checks every file against a trusted key before installing, backs up first, and keeps the previous version so it can go back."
        actions={
          <Button onClick={() => void doCheck()} disabled={busy || !s?.source}>
            Check for updates
          </Button>
        }
      />
      <ErrorNote error={st.error} />
      {!s ? (
        <Loading />
      ) : (
        <div className="grid grid-2">
          <Card title="This installation">
            <KeyValue
              items={[
                ["Version", <span className="mono">{s.version}</span>],
                ["Running release", s.running_release ?? "source checkout"],
                ["Active release", s.active_release ?? "–"],
                ["Previous release", s.state.previous ?? "–"],
                ["Deployment", <Badge tone="info">{s.deployment}</Badge>],
                ["Channel", s.channel],
                ["Installed releases", s.installed.length ? s.installed.map((r) => r.version).join(", ") : "none"],
              ]}
            />
            <p className="muted small mt">{DEPLOYMENT_TEXT[s.deployment] ?? ""}</p>
            {s.restart_pending && <Note tone="warn">A restart is pending to finish an update or restore.</Note>}
            {s.state.rolled_back_from && (
              <Note tone="warn">
                Version {s.state.rolled_back_from} failed to start three times
                {s.state.rolled_back_at ? ` (${fmtTime(new Date(s.state.rolled_back_at * 1000).toISOString())})` : ""}, so JARVIS went back to{" "}
                {s.active_release} and restored the backup made just before that update. It won't be offered or installed again.
              </Note>
            )}
            {s.state.pending && (
              <Note tone="info">
                Version {s.state.current} is starting for the first time. It's confirmed after it has run healthily for 90 seconds; if it fails to start
                three times, the launcher goes back to {s.state.previous ?? "the previous version"}.
              </Note>
            )}
            {manage && s.state.previous && (
              <div className="mt">
                <Button variant="danger" small onClick={() => setRollingBack(true)} disabled={busy || s.busy}>
                  Roll back to {s.state.previous}…
                </Button>
              </div>
            )}
          </Card>

          <Card title="Update source">
            <div className="stack">
              <Field label="Source" hint="An https address, or a folder on this machine, that holds index.json and signed packages.">
                <div className="row gap">
                  <input
                    value={source ?? s.source ?? ""}
                    onChange={(e) => setSource(e.target.value)}
                    placeholder="https://updates.example/jarvis/stable"
                    disabled={!manage}
                  />
                  {manage && source !== null && source !== (s.source ?? "") && (
                    <Button small onClick={() => setSavingSource(true)}>
                      Save…
                    </Button>
                  )}
                </div>
              </Field>
              <Toggle
                checked={s.auto_check}
                disabled={!manage}
                onChange={(v) => void run(() => setConfig("updates.auto_check", v)).then(st.reload)}
                label="Check once a day and let me know (never installs by itself)"
              />
              <Field label="Trusted signing keys">
                {s.trusted_keys.length ? (
                  <div className="row gap wrap">
                    {s.trusted_keys.map((k) => (
                      <Badge key={k} tone="ok">
                        {k}
                      </Badge>
                    ))}
                  </div>
                ) : (
                  <Note tone="warn">
                    No trusted keys are installed, so no update can be installed. Put the publisher's .pub file in data/update-keys. See
                    docs/guides/updates.md.
                  </Note>
                )}
              </Field>
              <p className="muted small">Last checked: {s.last_check?.checked_at ? fmtTime(s.last_check.checked_at) : "never"}</p>
            </div>
          </Card>

          {(check || s.last_check?.available) && (
            <Card title="Available update" className="span-all">
              {check && !check.available ? (
                <Note tone="ok">
                  You're on the latest version ({check.current}).
                  {check.failed_here?.length ? ` ${check.failed_here.join(", ")} failed to start on this computer and won't be offered again.` : ""}
                </Note>
              ) : (
                <AvailableUpdate
                  latest={check?.latest ?? s.last_check?.latest ?? null}
                  problems={check?.problems}
                  canInstall={manage && s.can_install && !s.busy}
                  onInstall={(version) => void run(() => api.post("/updates/install", { version }), "Install requested. Approve it under Approvals.")}
                  busy={busy}
                />
              )}
            </Card>
          )}

          <Card
            title="Backups"
            subtitle="Made before every update, rollback and restore. The last ten are kept. They contain your settings and encrypted secrets, so keep copies safe."
            actions={
              manage && (
                <Button small onClick={() => void run(() => api.post("/backups", { reason: "manual" }), "Backup created").then(st.reload)} disabled={busy}>
                  Back up now
                </Button>
              )
            }
          >
            {s.backups.length === 0 ? (
              <Empty>No backups yet.</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>Created</th>
                    <th>Reason</th>
                    <th>Version</th>
                    <th>Size</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {s.backups.map((b) => (
                    <tr key={b.name}>
                      <td className="nowrap" title={b.name}>
                        {b.created ? fmtTime(b.created) : b.name}
                      </td>
                      <td>{b.error ? <Badge tone="bad">unreadable</Badge> : b.reason}</td>
                      <td className="mono">{b.version ?? "–"}</td>
                      <td>{fmtBytes(b.size)}</td>
                      <td>
                        {manage && !b.error && (
                          <Button small variant="ghost" onClick={() => setRestoring(b)}>
                            Restore…
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>

          <Card title="History">
            {s.history.length === 0 ? (
              <Empty>No updates yet.</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Action</th>
                    <th>Versions</th>
                    <th>Result</th>
                  </tr>
                </thead>
                <tbody>
                  {s.history.map((h) => (
                    <tr key={h.id} title={h.notes ?? ""}>
                      <td className="nowrap">{fmtTime(h.ts)}</td>
                      <td>{h.action}</td>
                      <td className="mono small">
                        {h.from_version ?? "?"} → {h.to_version ?? "?"}
                      </td>
                      <td>
                        <Badge tone={h.status === "ok" || h.status === "confirmed" ? "ok" : h.status === "failed" ? "bad" : "dim"}>{h.status}</Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>

          <Card title="Echo Dot firmware" className="span-all">
            <Note tone="warn">{s.firmware}</Note>
            <p className="muted small">
              Speaker software (the JARVIS device agent) is updated with JARVIS itself. The Echo Dot's own operating system is never changed by
              JARVIS.
            </p>
          </Card>
        </div>
      )}

      {restoring && (
        <Confirm
          title="Restore this backup?"
          confirmLabel="Request restore"
          danger
          onClose={() => setRestoring(null)}
          onConfirm={async () => {
            await run(() => api.post(`/backups/${encodeURIComponent(restoring.name)}/restore`), "Restore requested. Approve it under Approvals.");
          }}
        >
          <p>
            Settings, secrets, routines, devices and history go back to how they were on {restoring.created ? fmtTime(restoring.created) : restoring.name}.
            A safety backup of the current state is made first. JARVIS restarts to apply it.
          </p>
        </Confirm>
      )}
      {savingSource && (
        <ReauthDialog
          title="Change the update source"
          description="JARVIS will look for updates here. Packages still have to be signed by a trusted key."
          confirmLabel="Save"
          onClose={() => setSavingSource(false)}
          onConfirm={async (cred) => {
            const r = await run(() => setConfig("updates.source", source || null, cred), "Saved");
            if (!r) return false;
            setSource(null);
            await st.reload();
          }}
        />
      )}
      {rollingBack && s && (
        <Confirm
          title={`Roll back to ${s.state.previous}?`}
          confirmLabel="Request rollback"
          danger
          onClose={() => setRollingBack(false)}
          onConfirm={async () => {
            await run(() => api.post("/updates/rollback"), "Rollback requested. Approve it under Approvals.");
          }}
        >
          <p>JARVIS switches back to the previous version and restores the backup made just before the update. Changes since then are lost.</p>
        </Confirm>
      )}
    </>
  );
}

function AvailableUpdate(props: {
  latest: { version: string; notes?: string; size?: number } | null;
  problems?: string[];
  canInstall: boolean;
  busy: boolean;
  onInstall: (version: string) => void;
}) {
  const l = props.latest;
  if (!l) return <Empty>No details.</Empty>;
  return (
    <div className="stack">
      <div className="row gap">
        <span className="big mono">{l.version}</span>
        {l.size ? <span className="muted">{fmtBytes(l.size)}</span> : null}
      </div>
      {l.notes && <p style={{ whiteSpace: "pre-wrap" }}>{l.notes}</p>}
      {!!props.problems?.length && (
        <Note tone="warn">
          This update can't be installed yet:
          <ul style={{ margin: "4px 0 0" }}>
            {props.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </Note>
      )}
      <div>
        <Button variant="primary" disabled={!props.canInstall || props.busy || !!props.problems?.length} onClick={() => props.onInstall(l.version)}>
          Install {l.version}…
        </Button>
        <p className="muted small mt">An owner must approve the install with their password or PIN. A backup is made first.</p>
      </div>
    </div>
  );
}
