import { FormEvent, useRef, useState } from "react";
import { api, Device, Reply, Status } from "../api";
import { fmtBytes, fmtDuration, fmtTime, fmtUsd, useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Empty, ErrorNote, Loading, Meter, Note, PageHeader, StateBadge, Thinking } from "../components/ui";

interface ScheduleItem {
  id: number;
  kind: string;
  name: string | null;
  message: string | null;
  state: string;
  local_due: string | null;
  remaining_seconds: number | null;
}

interface Activity {
  id: number;
  ts: string;
  kind: string;
  summary: string;
  device_id: string | null;
}

export default function Overview() {
  const { can } = useSession();
  const status = useApi<Status>("/status", { poll: 5000, topics: ["service.", "device."] });
  const devices = useApi<Device[]>(can("devices.read") ? "/devices" : null, { topics: ["device."] });
  const schedules = useApi<ScheduleItem[]>(can("scheduler.use") ? "/schedules" : null, { poll: 15000, topics: ["schedule."] });
  const activity = useApi<Activity[]>("/activity?limit=12", { topics: ["activity"] });
  const { run } = useAction();
  const s = status.data;

  return (
    <>
      <PageHeader
        title="Overview"
        subtitle={s ? `${s.product} ${s.version} on ${s.host} · up ${fmtDuration(s.uptime_seconds)} · ${s.timezone}` : "System status"}
      />
      <ErrorNote error={status.error} />
      {!s ? (
        <Loading />
      ) : (
        <div className="grid grid-4">
          <Card>
            <div className="stat">
              <span className="label">Devices online</span>
              <span className="value">
                {devices.data ? devices.data.filter((d) => d.online).length : "–"}
                <span className="muted small"> / {devices.data?.length ?? "–"}</span>
              </span>
            </div>
          </Card>
          <Card>
            <div className="stat">
              <span className="label">Timers · alarms · reminders</span>
              <span className="value">
                {s.scheduler ? `${s.scheduler.timers} · ${s.scheduler.alarms} · ${s.scheduler.reminders}` : "–"}
              </span>
            </div>
          </Card>
          <Card>
            <div className="stat">
              <span className="label">Claude</span>
              <span className="value" style={{ fontSize: 18 }}>
                {s.ai?.available ? s.ai.default_model : "Not connected"}
              </span>
              {s.ai && (
                <span className="muted small">
                  {fmtUsd(s.ai.month_spend_usd)} of {fmtUsd(s.ai.monthly_limit_usd)} this month
                </span>
              )}
            </div>
          </Card>
          <Card>
            <div className="stat">
              <span className="label">Pending approvals</span>
              <span className={`value ${s.pending_approvals ? "warn" : ""}`}>{s.pending_approvals}</span>
            </div>
          </Card>

          <Card title="System" className="span-2">
            <div className="grid grid-3">
              <Meter label={`CPU (${s.cpu_count} cores)`} value={s.cpu_percent} />
              <Meter label="Memory" value={s.memory.percent} detail={`${fmtBytes(s.memory.used)} of ${fmtBytes(s.memory.total)}`} />
              <Meter label="Disk" value={s.disk.percent} detail={`${fmtBytes(s.disk.used)} of ${fmtBytes(s.disk.total)}`} />
            </div>
            <p className="muted small mt">
              {s.host_health?.model && <>{s.host_health.model} · </>}
              {s.host_health?.temperature_c != null && <>{Math.round(s.host_health.temperature_c)} °C · </>}
              jarvisd uses {fmtBytes(s.process_memory_rss)} · Python {s.python} · {s.platform}
            </p>
            {s.host_health?.warnings.map((w) => (
              <Note key={w} tone="warn">{w}</Note>
            ))}
          </Card>

          <Card title="Ask Jarvis" className="span-2" subtitle="Typed here exactly as if spoken. Simple requests are answered locally.">
            <AskBox />
          </Card>

          <Card title="Services" className="span-2">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Service</th>
                    <th>State</th>
                    <th>Uptime</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {s.services.map((svc) => (
                    <tr key={svc.name}>
                      <td>
                        <div>{svc.name}</div>
                        <div className="muted small">{svc.last_error ? <span className="bad">{svc.last_error}</span> : svc.description}</div>
                      </td>
                      <td>
                        <StateBadge state={svc.state} />
                        {svc.restarts > 0 && <span className="muted small"> ×{svc.restarts}</span>}
                      </td>
                      <td className="mono">{fmtDuration(svc.uptime_seconds)}</td>
                      <td>
                        {can("system.admin") && (
                          <Button small variant="ghost" onClick={() => void run(() => api.post(`/services/${svc.name}/restart`), `Restarted ${svc.name}`).then(status.reload)}>
                            Restart
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="Coming up" className="span-2">
            {!can("scheduler.use") ? (
              <Empty>Your role can't see timers and alarms.</Empty>
            ) : !schedules.data?.length ? (
              <Empty>No timers, alarms or reminders. Try “Jarvis, set a timer for ten minutes”.</Empty>
            ) : (
              <div className="list">
                {schedules.data.slice(0, 8).map((i) => (
                  <div className="list-item" key={i.id}>
                    <Badge tone={i.state === "ringing" ? "warn" : "info"}>{i.kind}</Badge>
                    <div className="grow">
                      <div>{i.name || i.message || `${i.kind} ${i.id}`}</div>
                      <div className="muted small">
                        {i.kind === "timer" && i.remaining_seconds != null ? `${fmtDuration(i.remaining_seconds)} left` : fmtTime(i.local_due)}
                        {i.state !== "active" && ` · ${i.state}`}
                      </div>
                    </div>
                    <Button small variant="ghost" onClick={() => void run(() => api.post(`/schedules/${i.id}/cancel`), "Cancelled").then(schedules.reload)}>
                      Cancel
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title="Recent activity" className="span-all">
            {!activity.data?.length ? (
              <Empty>No activity yet. Activity history can be turned off in Settings → Privacy.</Empty>
            ) : (
              <div className="list">
                {activity.data.map((a) => (
                  <div className="list-item small" key={a.id}>
                    <span className="mono muted">{fmtTime(a.ts, true)}</span>
                    <Badge>{a.kind}</Badge>
                    <span className="grow">{a.summary}</span>
                    {a.device_id && <span className="muted">{a.device_id}</span>}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}
    </>
  );
}

function AskBox() {
  const [text, setText] = useState("");
  const [log, setLog] = useState<{ me: string; reply?: Reply; error?: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const ask = async (e: FormEvent) => {
    e.preventDefault();
    const q = text.trim();
    if (!q) return;
    setText("");
    setBusy(true);
    setLog((l) => [...l, { me: q }]);
    try {
      const reply = await api.post<Reply>("/assistant/ask", { text: q });
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, reply } : x)));
    } catch (err) {
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, error: err instanceof Error ? err.message : String(err) } : x)));
    } finally {
      setBusy(false);
      window.setTimeout(() => end.current?.scrollIntoView({ block: "nearest" }), 50);
    }
  };
  return (
    <div className="stack">
      <div className="chat" aria-live="polite">
        {log.length === 0 && <p className="muted small">Try “what time is it”, “set a pasta timer for 9 minutes” or “use Sonnet for this: explain DNS”.</p>}
        {log.map((x, i) => (
          <div key={i} className="stack-sm">
            <div className="bubble me">{x.me}</div>
            {x.reply && (
              <div className={`bubble jarvis ${x.reply.error ? "bad" : ""}`}>
                {x.reply.speech}
                <div className="meta">
                  {x.reply.level === 1 || !x.reply.model ? "answered locally" : `Claude · ${x.reply.model}`}
                  {x.reply.intent && ` · ${x.reply.intent}`}
                  {typeof x.reply.data?.attribution === "string" && ` · ${x.reply.data.attribution}`}
                </div>
              </div>
            )}
            {x.error && <div className="bubble jarvis bad">{x.error}</div>}
            {!x.reply && !x.error && busy && i === log.length - 1 && (
              <div className="bubble jarvis">
                <Thinking />
              </div>
            )}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form className="row gap" onSubmit={ask}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask Jarvis…" aria-label="Ask Jarvis" />
        <Button variant="primary" type="submit" disabled={busy || !text.trim()}>
          {busy ? "…" : "Ask"}
        </Button>
      </form>
    </div>
  );
}
