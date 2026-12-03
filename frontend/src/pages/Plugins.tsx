import { FormEvent, useState } from "react";
import { api } from "../api";
import { useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Empty, ErrorNote, Field, Loading, Modal, Note, PageHeader, ReauthDialog } from "../components/ui";

interface PluginInfo {
  id: string;
  name?: string;
  version?: string;
  description?: string;
  author?: string;
  licence?: string;
  bundled: boolean;
  enabled: boolean;
  loaded: boolean;
  error: string | null;
  compatible?: boolean;
  permissions?: { id: string; label: string }[];
  granted_permissions: string[];
  network_hosts?: string[];
  commands?: string[];
  tools?: string[];
}

export default function Plugins() {
  const { can } = useSession();
  const data = useApi<{ plugins: PluginInfo[]; allow_untrusted: boolean }>("/plugins", { topics: ["plugin."] });
  const [enabling, setEnabling] = useState<PluginInfo | null>(null);
  const [removing, setRemoving] = useState<PluginInfo | null>(null);
  const [details, setDetails] = useState<PluginInfo | null>(null);
  const [installPath, setInstallPath] = useState("");
  const { run, busy } = useAction();
  const manage = can("plugins.manage");

  const install = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.post<{ approval_id: string }>("/plugins/install", { path: installPath }), "Install requested. Approve it under Approvals.");
    if (r) setInstallPath("");
  };

  return (
    <>
      <PageHeader
        title="Plugins"
        subtitle="Plugins add voice commands and Claude tools. Each one gets only the permissions its manifest lists, and only after you confirm with your password or PIN."
      />
      <Note tone="warn">
        Plugins run inside JARVIS. The plugin SDK blocks anything a plugin wasn't granted, and a plugin that crashes or hangs is switched off
        automatically, but Python can't fully sandbox code. Only install plugins you trust. See docs/guides/plugins.md.
      </Note>
      <ErrorNote error={data.error} />
      <div className="grid grid-2 mt">
        {!data.data ? (
          <Loading />
        ) : data.data.plugins.length === 0 ? (
          <Card className="span-all">
            <Empty>No plugins found.</Empty>
          </Card>
        ) : (
          data.data.plugins.map((p) => (
            <Card
              key={p.id}
              title={
                <span className="row gap">
                  {p.name ?? p.id} <span className="muted small">{p.version}</span>
                </span>
              }
              subtitle={p.description}
              actions={
                <>
                  {p.bundled && <Badge tone="info">bundled</Badge>}
                  <Badge tone={p.loaded ? "ok" : p.enabled ? "warn" : "dim"}>{p.loaded ? "running" : p.enabled ? "enabled, not loaded" : "off"}</Badge>
                </>
              }
            >
              <div className="stack">
                {p.error && <Note tone="bad">{p.error}</Note>}
                {p.compatible === false && <Note tone="warn">Not compatible with this JARVIS version.</Note>}
                <div>
                  <div className="section-label" style={{ marginTop: 0 }}>
                    Permissions
                  </div>
                  <div className="row gap wrap">
                    {(p.permissions ?? []).length === 0 && <span className="muted small">none</span>}
                    {(p.permissions ?? []).map((perm) => (
                      <Badge key={perm.id} tone={p.granted_permissions.includes(perm.id) ? "ok" : "dim"} title={perm.id}>
                        {perm.label}
                      </Badge>
                    ))}
                  </div>
                  {!!p.network_hosts?.length && <p className="muted small mt">Internet hosts: {p.network_hosts.join(", ")}</p>}
                </div>
                <p className="muted small">
                  {p.author ?? "unknown author"} · {p.licence ?? "licence unknown"}
                </p>
                <div className="row gap wrap">
                  {manage && !p.enabled && (
                    <Button small variant="primary" disabled={!p.name || p.compatible === false} onClick={() => setEnabling(p)}>
                      Enable…
                    </Button>
                  )}
                  {manage && p.enabled && (
                    <Button small onClick={() => void run(() => api.post(`/plugins/${p.id}/disable`), "Disabled").then(data.reload)}>
                      Disable
                    </Button>
                  )}
                  <Button
                    small
                    variant="ghost"
                    onClick={() => void run(() => api.get<PluginInfo>(`/plugins/${p.id}`)).then((x) => x && setDetails(x))}
                  >
                    Details
                  </Button>
                  {manage && !p.bundled && (
                    <Button small variant="danger" onClick={() => setRemoving(p)}>
                      Uninstall…
                    </Button>
                  )}
                </div>
              </div>
            </Card>
          ))
        )}
        {manage && (
          <Card title="Install a plugin" className="span-all" subtitle="From a folder on the JARVIS machine. Nothing is copied until an owner approves it.">
            <form className="row gap" onSubmit={install}>
              <input value={installPath} onChange={(e) => setInstallPath(e.target.value)} placeholder="/home/pi/plugins/my_plugin" aria-label="Plugin folder" />
              <Button type="submit" disabled={busy || !installPath}>
                Request install
              </Button>
            </form>
          </Card>
        )}
      </div>

      {enabling && (
        <ReauthDialog
          title={`Enable ${enabling.name}`}
          description={
            <div className="stack">
              <span>This grants:</span>
              <ul style={{ margin: 0 }}>
                {(enabling.permissions ?? []).map((x) => (
                  <li key={x.id}>{x.label}</li>
                ))}
                {(enabling.permissions ?? []).length === 0 && <li>No special permissions</li>}
              </ul>
            </div>
          }
          confirmLabel="Enable"
          onClose={() => setEnabling(null)}
          onConfirm={async (cred) => {
            const r = await run(() => api.post(`/plugins/${enabling.id}/enable`, cred), "Plugin enabled");
            if (!r) return false;
            await data.reload();
          }}
        />
      )}
      {removing && (
        <ReauthDialog
          title={`Uninstall ${removing.name ?? removing.id}`}
          description="The plugin's files and its stored data are deleted."
          confirmLabel="Uninstall"
          danger
          onClose={() => setRemoving(null)}
          onConfirm={async (cred) => {
            const r = await run(() => api.del(`/plugins/${removing.id}`, cred), "Uninstalled");
            if (!r) return false;
            await data.reload();
          }}
        />
      )}
      {details && (
        <Modal title={details.name ?? details.id} onClose={() => setDetails(null)}>
          <div className="stack">
            <Field label="Voice commands">
              <span>{details.commands?.length ? details.commands.join(", ") : "none (or not loaded)"}</span>
            </Field>
            <Field label="Claude tools">
              <span>{details.tools?.length ? details.tools.map((t) => `${details.id}__${t}`).join(", ") : "none"}</span>
            </Field>
            <Field label="Granted permissions">
              <span>{details.granted_permissions.join(", ") || "none"}</span>
            </Field>
          </div>
        </Modal>
      )}
    </>
  );
}
