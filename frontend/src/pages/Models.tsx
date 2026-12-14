import { FormEvent, useState } from "react";
import { AiStatus, api, Model, setConfig } from "../api";
import { fmtUsd, useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Confirm, Empty, ErrorNote, Field, KeyValue, Loading, Note, PageHeader } from "../components/ui";

interface Models {
  default: string;
  alias: string;
  roles: Record<string, string>;
  levels: Record<string, { effort: string; max_tokens: number }>;
  models: Model[];
}

interface Usage {
  by_model: { model: string; requests: number; input_tokens: number; output_tokens: number; cost_usd: number; avg_latency_ms: number }[];
  month_spend_usd: number;
  monthly_limit_usd: number;
  note: string;
}

interface ToolInfo {
  name: string;
  description: string;
  permission: string;
  sensitive: boolean;
  source: string;
}

export default function ModelsPage() {
  const { can } = useSession();
  const status = useApi<AiStatus>("/ai/status", { topics: ["ai."] });
  const models = useApi<Models>("/ai/models", { topics: ["ai."] });
  const usage = useApi<Usage>("/ai/usage");
  const tools = useApi<ToolInfo[]>("/ai/tools");
  const config = useApi<{ ai: { monthly_spend_limit_usd: number; allow_tools: boolean; discover_models: boolean; enabled: boolean } }>(
    can("config.read") ? "/config" : null,
  );
  const { run, busy } = useAction();
  const s = status.data;

  const reloadAll = () => Promise.all([status.reload(), models.reload(), usage.reload()]).then(() => undefined);

  return (
    <>
      <PageHeader
        title="AI models"
        subtitle="Claude is the only language model JARVIS uses. Everyday commands are handled locally; Claude is used only for open questions, and the bigger models only when you ask for them."
      />
      <div className="grid grid-2">
        <Card title="Claude connection">
          {!s ? (
            <Loading />
          ) : (
            <div className="stack">
              <div className="row gap">
                <Badge tone={s.available ? "ok" : "warn"}>{s.available ? "Connected" : "Not connected"}</Badge>
                {s.credential_source && <span className="muted small">key from {s.credential_source}</span>}
              </div>
              {!s.available && s.reason && <Note tone="warn">{s.reason}</Note>}
              <KeyValue
                items={[
                  ["Default model", s.default_model ?? "–"],
                  ["Estimated spend this month", `${fmtUsd(s.month_spend_usd)} of ${fmtUsd(s.monthly_limit_usd)} limit`],
                  ["Last routed", s.last_route ? `${String(s.last_route.model ?? "")} (level ${String(s.last_route.level ?? "")})` : "–"],
                ]}
              />
              {can("secrets.manage") && <Credential connected={s.available || !!s.credential_source} onChange={reloadAll} />}
              <p className="muted small">
                JARVIS needs an API key from the Claude Console; it can't use your claude.ai sign-in. With Claude Max, link a Console
                organisation under Settings → Billing → API credits on claude.ai, and the plan's monthly API credit pays for it. JARVIS never
                buys credits and stops calling Claude when the monthly limit below is reached. Anthropic's data
                handling: <a href={s.retention_notice ?? "https://www.anthropic.com/legal/privacy"} target="_blank" rel="noreferrer">privacy policy</a>.
              </p>
            </div>
          )}
        </Card>

        <Card title="Routing">
          <div className="stack">
            <div className="list">
              <RouteLevel n={1} name="Local" detail="Timers, alarms, weather, music, smart home, calendar, sums, spellings… answered on this machine. No data leaves the house." />
              <RouteLevel n={2} name="Default" detail={`${models.data?.default ?? "newest Haiku"} · open questions and conversation`} />
              <RouteLevel n={3} name="Advanced" detail="Sonnet · only when you ask: “use Sonnet for this…”" />
              <RouteLevel n={4} name="Deep" detail="Opus · only when you ask: “use Opus…” or “think hard about…”" />
            </div>
            <p className="muted small">JARVIS never switches to a bigger model on its own. Conversations are temporary and forgotten after a short pause.</p>
            {config.data && can("config.write") && (
              <div className="form-grid">
                <Field label="Monthly spend limit (US$)" hint="Estimated from token counts. 0 turns Claude off.">
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    defaultValue={config.data.ai.monthly_spend_limit_usd}
                    onBlur={(e) =>
                      void run(() => setConfig("ai.monthly_spend_limit_usd", Number(e.target.value)), "Spend limit saved").then(status.reload)
                    }
                  />
                </Field>
              </div>
            )}
          </div>
        </Card>

        <Card
          title="Models"
          className="span-all"
          subtitle="From config/models.yaml plus any newer models found through the Anthropic Models API. Nothing is hard-coded."
          actions={
            can("ai.configure") && (
              <Button
                small
                disabled={busy || !s?.available}
                onClick={() => void run(() => api.post<{ added: string[] }>("/ai/models/discover"), (r) => (r.added.length ? `Found ${r.added.join(", ")}` : "No new models")).then(models.reload)}
              >
                Look for new models
              </Button>
            )
          }
        >
          <ErrorNote error={models.error} />
          {!models.data ? (
            <Loading />
          ) : (
            <>
              {can("ai.configure") && (
                <div className="row gap wrap">
                  <span className="muted">Default (level 2):</span>
                  <select
                    style={{ width: 280 }}
                    value={models.data.alias}
                    onChange={(e) => void run(() => api.put("/ai/default", { model: e.target.value }), "Default model saved").then(reloadAll)}
                    aria-label="Default model"
                  >
                    {["latest:haiku", "latest:sonnet", "latest:opus"].map((a) => (
                      <option key={a} value={a}>
                        {a} (newest {a.split(":")[1]})
                      </option>
                    ))}
                    {models.data.models.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.display_name} ({m.id})
                      </option>
                    ))}
                  </select>
                  <span className="muted small">Using an alias means JARVIS moves to newer releases of that family automatically.</span>
                </div>
              )}
              <div className="table-wrap mt">
                <table>
                  <thead>
                    <tr>
                      <th>Model</th>
                      <th>Family</th>
                      <th>Released</th>
                      <th>Context</th>
                      <th>Price per M tokens (in / out)</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {models.data.models.map((m) => (
                      <tr key={m.id}>
                        <td>
                          <div className="row gap">
                            {m.display_name}
                            {m.is_default && <Badge tone="info">default</Badge>}
                            {m.lifecycle !== "active" && <Badge tone="warn">{m.lifecycle}</Badge>}
                          </div>
                          <div className="mono muted">{m.id}</div>
                        </td>
                        <td>{m.family}</td>
                        <td>{m.released}</td>
                        <td>{(m.context_tokens / 1000).toLocaleString("en-GB")}k</td>
                        <td>{m.price_in || m.price_out ? `${fmtUsd(m.price_in)} / ${fmtUsd(m.price_out)}` : "unknown"}</td>
                        <td>
                          <Badge>{m.source}</Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </Card>

        <Card title="Usage (last 31 days)" subtitle={usage.data?.note}>
          {!usage.data?.by_model.length ? (
            <Empty>No Claude requests yet.</Empty>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Requests</th>
                  <th>Tokens in / out</th>
                  <th>Est. cost</th>
                </tr>
              </thead>
              <tbody>
                {usage.data.by_model.map((u) => (
                  <tr key={u.model}>
                    <td className="mono">{u.model}</td>
                    <td>{u.requests}</td>
                    <td>
                      {u.input_tokens.toLocaleString("en-GB")} / {u.output_tokens.toLocaleString("en-GB")}
                    </td>
                    <td>{fmtUsd(u.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Tools Claude may use" subtitle="Each tool checks the asking person's permissions. None can reach the operating system shell.">
          {!tools.data ? (
            <Loading />
          ) : (
            <div className="list">
              {tools.data.map((t) => (
                <div className="list-item small" key={t.name}>
                  <div className="grow">
                    <div className="mono">{t.name}</div>
                    <div className="muted">{t.description}</div>
                  </div>
                  <Badge>{t.source}</Badge>
                  {t.sensitive && <Badge tone="warn">needs approval</Badge>}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

function RouteLevel(props: { n: number; name: string; detail: string }) {
  return (
    <div className="list-item">
      <span className="step-no">{props.n}</span>
      <div>
        <div>{props.name}</div>
        <div className="muted small">{props.detail}</div>
      </div>
    </div>
  );
}

function Credential(props: { connected: boolean; onChange: () => Promise<void> }) {
  const [key, setKey] = useState("");
  const [confirm, setConfirm] = useState(false);
  const { run, busy } = useAction();
  const save = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.put<{ ok: boolean; models_added?: string[] }>("/ai/credential", { api_key: key }), "API key saved and verified");
    setKey("");
    if (r) await props.onChange();
  };
  return (
    <form className="stack" onSubmit={save} autoComplete="off">
      <Field label="Anthropic API key" hint="Stored encrypted on this machine. It is checked with a free Models API call and never shown again.">
        <input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="sk-ant-…" autoComplete="off" spellCheck={false} />
      </Field>
      <div className="row gap">
        <Button type="submit" variant="primary" disabled={busy || key.length < 20}>
          {busy ? "Checking…" : props.connected ? "Replace key" : "Save key"}
        </Button>
        {props.connected && (
          <Button variant="danger" onClick={() => setConfirm(true)}>
            Remove key
          </Button>
        )}
      </div>
      {confirm && (
        <Confirm
          title="Remove the API key?"
          danger
          confirmLabel="Remove"
          onClose={() => setConfirm(false)}
          onConfirm={() => run(() => api.del("/ai/credential"), "API key removed").then(props.onChange)}
        >
          JARVIS will keep working for local commands; open questions will say Claude isn't connected.
        </Confirm>
      )}
    </form>
  );
}
