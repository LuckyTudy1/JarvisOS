import { Fragment, useEffect, useRef, useState } from "react";
import { JarvisEvent } from "../api";
import { events, fmtTime, useApi } from "../hooks";
import { Badge, Card, Empty, ErrorNote, Json, Loading, PageHeader, Tabs } from "../components/ui";

interface LogRecord {
  ts: number;
  time: string;
  level: string;
  source: string;
  message: string;
}

interface AuditRecord {
  id: number;
  ts: string;
  actor: string;
  action: string;
  target: string | null;
  result: string;
  details: unknown;
  ip: string | null;
}

type Tab = "logs" | "audit" | "events";

const LEVEL_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "dim"> = {
  DEBUG: "dim",
  INFO: "info",
  WARNING: "warn",
  ERROR: "bad",
  CRITICAL: "bad",
};

export default function Logs() {
  const [tab, setTab] = useState<Tab>("logs");
  return (
    <>
      <PageHeader
        title="Logs"
        subtitle="Logs are kept on this machine. Secrets, tokens and API keys are removed before anything is written."
      />
      <Tabs
        tabs={[
          { id: "logs", label: "System log" },
          { id: "audit", label: "Audit trail" },
          { id: "events", label: "Live events" },
        ]}
        value={tab}
        onChange={setTab}
      />
      <div className="mt">
        {tab === "logs" && <SystemLog />}
        {tab === "audit" && <Audit />}
        {tab === "events" && <LiveEvents />}
      </div>
    </>
  );
}

function SystemLog() {
  const [level, setLevel] = useState("INFO");
  const [source, setSource] = useState("");
  const [search, setSearch] = useState("");
  const [live, setLive] = useState(true);
  const q = new URLSearchParams({ level, limit: "500" });
  if (source) q.set("source", source);
  if (search) q.set("search", search);
  const logs = useApi<LogRecord[]>(`/logs?${q}`, { poll: live ? 3000 : undefined });
  const rows = [...(logs.data ?? [])].reverse();
  return (
    <Card
      title="System log"
      subtitle="The most recent entries since JARVIS started. Warnings and errors are also kept in the database."
      actions={
        <label className="row gap small">
          <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Follow
        </label>
      }
    >
      <div className="row gap wrap" style={{ marginBottom: 12 }}>
        <select value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Minimum level">
          {["DEBUG", "INFO", "WARNING", "ERROR"].map((l) => (
            <option key={l}>{l}</option>
          ))}
        </select>
        <input placeholder="Source (e.g. jarvis.voice)" value={source} onChange={(e) => setSource(e.target.value)} aria-label="Source" />
        <input placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search" />
      </div>
      <ErrorNote error={logs.error} />
      {!logs.data ? (
        <Loading />
      ) : rows.length === 0 ? (
        <Empty>Nothing matches.</Empty>
      ) : (
        <div className="table-wrap" style={{ maxHeight: 560, overflowY: "auto" }}>
          <table className="table mono-table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Level</th>
                <th>Source</th>
                <th>Message</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.ts}-${i}`}>
                  <td className="nowrap">{r.time}</td>
                  <td>
                    <Badge tone={LEVEL_TONE[r.level] ?? "dim"}>{r.level}</Badge>
                  </td>
                  <td className="muted nowrap">{r.source}</td>
                  <td className="wrap-text">{r.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Audit() {
  const [action, setAction] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const q = new URLSearchParams({ limit: "300" });
  if (action) q.set("action", action.includes("*") ? action : `${action}*`);
  const audit = useApi<AuditRecord[]>(`/audit?${q}`, { topics: ["approval.", "auth.", "security."] });
  return (
    <Card
      title="Audit trail"
      subtitle="Every sign-in, permission change, approval and sensitive action, with who did it and from where."
    >
      <div className="row gap" style={{ marginBottom: 12 }}>
        <input placeholder="Filter by action (e.g. auth., plugins., approval.)" value={action} onChange={(e) => setAction(e.target.value)} aria-label="Action filter" />
      </div>
      <ErrorNote error={audit.error} />
      {!audit.data ? (
        <Loading />
      ) : audit.data.length === 0 ? (
        <Empty>No audit entries.</Empty>
      ) : (
        <div className="table-wrap" style={{ maxHeight: 560, overflowY: "auto" }}>
          <table className="table">
            <thead>
              <tr>
                <th>When</th>
                <th>Who</th>
                <th>Action</th>
                <th>Target</th>
                <th>Result</th>
                <th>From</th>
              </tr>
            </thead>
            <tbody>
              {audit.data.map((r) => (
                <Fragment key={r.id}>
                  <tr onClick={() => setOpen(open === r.id ? null : r.id)} style={{ cursor: "pointer" }}>
                    <td className="nowrap">{fmtTime(r.ts)}</td>
                    <td>{r.actor}</td>
                    <td className="mono">{r.action}</td>
                    <td className="muted">{r.target ?? ""}</td>
                    <td>
                      <Badge tone={/^(ok|approved|success)/.test(r.result) ? "ok" : /denied|fail|error|refused/.test(r.result) ? "bad" : "dim"}>
                        {r.result}
                      </Badge>
                    </td>
                    <td className="muted">{r.ip ?? ""}</td>
                  </tr>
                  {open === r.id && (
                    <tr>
                      <td colSpan={6}>
                        <Json value={r.details} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function LiveEvents() {
  const [filter, setFilter] = useState("");
  const history = useApi<JarvisEvent[]>("/events/history?limit=200");
  const [live, setLive] = useState<JarvisEvent[]>([]);
  const [paused, setPaused] = useState(false);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;
  // Subscribe to the hub directly: useEvents debounces bursts, and here every event matters.
  useEffect(
    () =>
      events.subscribe((e) => {
        if (!pausedRef.current) setLive((l) => [e, ...l].slice(0, 300));
      }),
    [],
  );
  const all = [...live, ...[...(history.data ?? [])].reverse()].filter((e) => !filter || e.topic.startsWith(filter));
  return (
    <Card
      title="Event bus"
      subtitle="What JARVIS's services are telling each other. Audio and secret events are never shown here."
      actions={
        <label className="row gap small">
          <input type="checkbox" checked={paused} onChange={(e) => setPaused(e.target.checked)} /> Pause
        </label>
      }
    >
      <div className="row gap" style={{ marginBottom: 12 }}>
        <input placeholder="Topic prefix (e.g. voice., device.)" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Topic filter" />
      </div>
      {!history.data && !live.length ? (
        <Loading />
      ) : all.length === 0 ? (
        <Empty>No events yet.</Empty>
      ) : (
        <div className="stack" style={{ maxHeight: 560, overflowY: "auto" }}>
          {all.map((e, i) => (
            <details key={`${e.ts}-${i}`} className="event-row">
              <summary>
                <span className="muted small nowrap">{fmtTime(e.ts, true)}</span> <span className="mono accent">{e.topic}</span>
                {e.source && <span className="muted small"> · {e.source}</span>}
              </summary>
              <Json value={e.data} />
            </details>
          ))}
        </div>
      )}
    </Card>
  );
}
