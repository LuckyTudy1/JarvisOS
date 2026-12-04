import { FormEvent, useState } from "react";
import { AiStatus, api, LocalAiStatus, Model, setConfig } from "../api";
import { fmtUsd, useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Confirm, Empty, ErrorNote, Field, KeyValue, Loading, Note, PageHeader, Toggle } from "../components/ui";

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
  const config = useApi<{
    ai: {
      monthly_spend_limit_usd: number;
      allow_tools: boolean;
      discover_models: boolean;
      enabled: boolean;
      local: { enabled: boolean; check_wikipedia: boolean; answer_big_questions: boolean };
    };
  }>(
    can("config.read") ? "/config" : null,
  );
  const { run, busy } = useAction();
  const s = status.data;

  const reloadAll = () => Promise.all([status.reload(), models.reload(), usage.reload()]).then(() => undefined);

  return (
    <>
      <PageHeader
        title="AI models"
        subtitle="Everyday questions are answered by a small open model running on this computer, at no cost. Claude is optional: if you connect it, it takes the big jobs, and the bigger Claude models are used only when you ask for them."
      />
      <div className="grid grid-2">
        <LocalModelCard
          status={s?.local}
          settings={config.data?.ai.local}
          canEdit={!!config.data && can("config.write")}
          onChange={() => Promise.all([status.reload(), config.reload()]).then(() => undefined)}
        />

        <Card title="Claude connection (optional)">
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
                A Claude.ai subscription (Pro/Max) can't be used by other software. JARVIS needs an API key from the Anthropic Console, which
                is billed separately. JARVIS never buys credits and stops calling Claude when the monthly limit is reached. Anthropic's data
                handling: <a href={s.retention_notice ?? "https://www.anthropic.com/legal/privacy"} target="_blank" rel="noreferrer">privacy policy</a>.
              </p>
            </div>
          )}
        </Card>

        <Card title="Routing">
          <div className="stack">
            <div className="list">
              <RouteLevel
                n={1}
                name="Local"
                detail="Built-in skills (timers, weather, music, smart home, sums, spelling…) and everyday questions, answered on this machine by the local model. Only a Wikipedia look-up leaves the house."
              />
              <RouteLevel n={2} name="Default" detail={`${models.data?.default ?? "newest Haiku"} · big jobs (essays, plans, code), and everything else if the local model isn't installed`} />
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
          JARVIS keeps working for local commands, and the local model still answers everyday questions if it's installed. Big jobs will say
          Claude isn't connected.
        </Confirm>
      )}
    </form>
  );
}

function LocalModelCard(props: {
  status?: LocalAiStatus;
  settings?: { enabled: boolean; check_wikipedia: boolean; answer_big_questions: boolean };
  canEdit: boolean;
  onChange: () => Promise<void>;
}) {
  const { run, busy } = useAction();
  const st = props.status;
  const set = (path: string, value: boolean, done: string) => void run(() => setConfig(`ai.local.${path}`, value), done).then(props.onChange);
  const last = st?.last;
  return (
    <Card title="Local model">
      {!st ? (
        <Loading />
      ) : (
        <div className="stack">
          <div className="row gap">
            <Badge tone={st.available ? "ok" : st.enabled ? "warn" : undefined}>
              {st.available ? (st.loaded ? "Ready" : "Installed") : st.enabled ? "Not installed" : "Switched off"}
            </Badge>
            <span className="mono muted small">{st.model}</span>
          </div>
          {!st.available && st.enabled && <Note tone="warn">{st.reason}</Note>}
          <KeyValue
            items={[
              ["Model", `${st.display_name}${st.model_size_mb ? ` · ${(st.model_size_mb / 1024).toFixed(1)} GB` : ""}`],
              ["Loaded", st.loaded ? `yes${st.load_seconds != null ? `, in ${st.load_seconds} s` : ""} · ${st.threads} threads` : "no"],
              [
                "Last answer",
                last
                  ? `${(last.latency_ms / 1000).toFixed(1)} s` +
                    (last.first_words_ms != null ? ` (first words after ${(last.first_words_ms / 1000).toFixed(1)} s)` : "") +
                    ` · ${last.answer_tokens} tokens${last.used_wikipedia ? " · used Wikipedia" : ""}`
                  : "–",
              ],
            ]}
          />
          {props.canEdit && props.settings && (
            <div className="stack">
              <Toggle checked={props.settings.enabled} disabled={busy} onChange={(v) => set("enabled", v, v ? "Local model on" : "Local model off")} label="Answer everyday questions with the local model" />
              <Toggle
                checked={props.settings.check_wikipedia}
                disabled={busy}
                onChange={(v) => set("check_wikipedia", v, "Saved")}
                label="Check Wikipedia first when online (more accurate facts; the question's topic is sent to Wikipedia)"
              />
              <Toggle
                checked={props.settings.answer_big_questions}
                disabled={busy}
                onChange={(v) => set("answer_big_questions", v, "Saved")}
                label="Let it try big jobs when Claude isn't connected (answers will be rough)"
              />
            </div>
          )}
          <p className="muted small">
            A free, openly licensed model (Apache 2.0) run by llama.cpp on this computer: no account, no bill, and your question stays in the
            house. It's good at facts, everyday help and homework, but small models can get details wrong, so check anything important. Sums
            and spellings are worked out exactly, not by the model.
            {!st.library_installed && (
              <>
                {" "}
                To install it on a Raspberry Pi 5 or similar (8 GB recommended), run <code>sudo deploy/install.sh --local-ai</code>.
              </>
            )}
          </p>
        </div>
      )}
    </Card>
  );
}
