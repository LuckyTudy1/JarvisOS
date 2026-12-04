import { useState } from "react";
import { api } from "../api";
import { fmtTime, useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Confirm, Empty, ErrorNote, Field, Loading, Modal, Note, PageHeader, Tabs, Toggle } from "../components/ui";

type Obj = Record<string, unknown>;

interface Definition {
  name: string;
  description?: string;
  triggers: Obj[];
  conditions: Obj[];
  actions: Obj[];
  device?: string;
}

interface Routine {
  id: number;
  name: string;
  enabled: boolean;
  definition: Definition;
  updated_at: string;
  last_run: string | null;
}

interface Run {
  id: number;
  routine_id: number;
  ts: string;
  trigger: string;
  status: string;
  log: string[];
}

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

const TRIGGERS: Record<string, { label: string; make: () => Obj }> = {
  phrase: { label: "When I say…", make: () => ({ type: "phrase", phrases: [""] }) },
  time: { label: "At a time", make: () => ({ type: "time", at: "07:00", days: [] }) },
  event: { label: "When something happens", make: () => ({ type: "event", topic: "alarm.stopped", match: {} }) },
  manual: { label: "Only when run by hand", make: () => ({ type: "manual" }) },
};

const CONDITIONS: Record<string, { label: string; make: () => Obj }> = {
  time_between: { label: "Only between times", make: () => ({ type: "time_between", after: "06:00", before: "22:00" }) },
  days: { label: "Only on days", make: () => ({ type: "days", days: ["mon", "tue", "wed", "thu", "fri"] }) },
  device_online: { label: "Only if a device is online", make: () => ({ type: "device_online", device_id: "" }) },
  music_playing: { label: "Only if music is (not) playing", make: () => ({ type: "music_playing", value: true }) },
  home_state: { label: "Only if a home device is in a state", make: () => ({ type: "home_state", entity_id: "", state: "on" }) },
};

const ACTIONS: Record<string, { label: string; make: () => Obj }> = {
  say: { label: "Say", make: () => ({ type: "say", text: "" }) },
  notify: { label: "Announce on speakers", make: () => ({ type: "notify", text: "" }) },
  weather: { label: "Weather report", make: () => ({ type: "weather", day: "today" }) },
  news: { label: "News headlines", make: () => ({ type: "news", category: "uk", count: 3 }) },
  agenda: { label: "Calendar agenda", make: () => ({ type: "agenda", day: "today" }) },
  smarthome: { label: "Smart-home device", make: () => ({ type: "smarthome", target: "", action: "on" }) },
  music: { label: "Play music", make: () => ({ type: "music", query: "" }) },
  music_stop: { label: "Stop music", make: () => ({ type: "music_stop" }) },
  volume: { label: "Set volume", make: () => ({ type: "volume", level: 40 }) },
  timer: { label: "Start a timer", make: () => ({ type: "timer", seconds: 600, name: "" }) },
  wait: { label: "Wait", make: () => ({ type: "wait", seconds: 5 }) },
  command: { label: "Run a voice command", make: () => ({ type: "command", text: "" }) },
  run_routine: { label: "Run another routine", make: () => ({ type: "run_routine", name: "" }) },
  next_alarm: { label: "Say when the next alarm is", make: () => ({ type: "next_alarm" }) },
  quiet_mode: { label: "Quiet mode", make: () => ({ type: "quiet_mode", on: true }) },
};

export default function Automations() {
  const { can } = useSession();
  const routines = useApi<{ routines: Routine[] }>("/automations", { topics: ["automation."] });
  const runs = useApi<{ runs: Run[] }>("/automations/runs", { topics: ["automation.run"] });
  const schema = useApi<{ examples: Definition[] }>("/automations/schema");
  const [editing, setEditing] = useState<{ id: number | null; def: Definition; enabled: boolean } | null>(null);
  const [deleting, setDeleting] = useState<Routine | null>(null);
  const { run } = useAction();
  const manage = can("automations.manage");
  const list = routines.data?.routines ?? [];
  const names = Object.fromEntries(list.map((r) => [r.id, r.name]));

  const blank = (): Definition => ({ name: "", triggers: [TRIGGERS.phrase.make()], conditions: [], actions: [ACTIONS.say.make()], device: "trigger" });
  const reload = () => Promise.all([routines.reload(), runs.reload()]).then(() => undefined);

  return (
    <>
      <PageHeader
        title="Automations"
        subtitle="Routines run actions from a phrase, a time or an event. They can't run programs or shell commands, can't loop, and are limited to 6 runs a minute."
        actions={
          manage && (
            <Button variant="primary" onClick={() => setEditing({ id: null, def: blank(), enabled: true })}>
              New routine
            </Button>
          )
        }
      />
      <ErrorNote error={routines.error} />
      <div className="grid grid-2">
        <Card title="Routines" className="span-2">
          {!routines.data ? (
            <Loading />
          ) : list.length === 0 ? (
            <Empty>No routines yet. Start from an example below, or create one.</Empty>
          ) : (
            <div className="list">
              {list.map((r) => (
                <div className="list-item" key={r.id}>
                  <Toggle
                    checked={r.enabled}
                    disabled={!manage}
                    onChange={(v) => void run(() => api.put(`/automations/${r.id}`, { definition: r.definition, enabled: v })).then(reload)}
                    label={undefined}
                  />
                  <div className="grow">
                    <div>{r.name}</div>
                    <div className="muted small">{describe(r.definition)}</div>
                  </div>
                  <span className="muted small">{r.last_run ? `last run ${fmtTime(r.last_run)}` : "never run"}</span>
                  {manage && (
                    <>
                      <Button small onClick={() => void run(() => api.post<{ status: string; reason?: string }>(`/automations/${r.id}/run`), (x) => `Run ${x.status}${x.reason ? `: ${x.reason}` : ""}`).then(reload)}>
                        Run
                      </Button>
                      <Button small variant="ghost" onClick={() => setEditing({ id: r.id, def: structuredClone(r.definition), enabled: r.enabled })}>
                        Edit
                      </Button>
                      <Button small variant="ghost" onClick={() => setDeleting(r)}>
                        Delete
                      </Button>
                    </>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card title="Recent runs">
          {!runs.data?.runs.length ? (
            <Empty>No runs yet.</Empty>
          ) : (
            <div className="list">
              {runs.data.runs.slice(0, 12).map((x) => (
                <details className="list-item small" key={x.id} style={{ display: "block" }}>
                  <summary className="row gap" style={{ cursor: "pointer" }}>
                    <Badge tone={x.status === "ok" ? "ok" : x.status === "skipped" ? "warn" : "bad"}>{x.status}</Badge>
                    <span className="grow">{names[x.routine_id] ?? `#${x.routine_id}`}</span>
                    <span className="muted">
                      {x.trigger} · {fmtTime(x.ts, true)}
                    </span>
                  </summary>
                  <pre className="json mt">{x.log.join("\n") || "(no log)"}</pre>
                </details>
              ))}
            </div>
          )}
        </Card>

        <Card title="Examples">
          <div className="list">
            {(schema.data?.examples ?? []).map((ex) => (
              <div className="list-item" key={ex.name}>
                <div className="grow">
                  <div>{ex.name}</div>
                  <div className="muted small">{describe(ex)}</div>
                </div>
                {manage && (
                  <Button small onClick={() => setEditing({ id: null, def: structuredClone(ex), enabled: true })}>
                    Use
                  </Button>
                )}
              </div>
            ))}
          </div>
        </Card>
      </div>

      {editing && (
        <Builder
          initial={editing.def}
          enabled={editing.enabled}
          routineNames={list.filter((r) => r.id !== editing.id).map((r) => r.name)}
          onClose={() => setEditing(null)}
          onSave={async (def, enabled) => {
            const r = await run(
              () => (editing.id ? api.put(`/automations/${editing.id}`, { definition: def, enabled }) : api.post("/automations", { definition: def, enabled })),
              "Routine saved",
            );
            if (r) {
              await reload();
              setEditing(null);
            }
          }}
        />
      )}
      {deleting && (
        <Confirm
          title={`Delete ${deleting.name}?`}
          danger
          confirmLabel="Delete"
          onClose={() => setDeleting(null)}
          onConfirm={() => run(() => api.del(`/automations/${deleting.id}`), "Deleted").then(reload)}
        >
          Its run history is deleted too.
        </Confirm>
      )}
    </>
  );
}

function describe(d: Definition): string {
  const t = (d.triggers ?? [])
    .map((x) => {
      if (x.type === "phrase") return `say “${(x.phrases as string[]).join("” / “")}”`;
      if (x.type === "time") return `at ${String(x.at)}${(x.days as string[])?.length ? ` on ${(x.days as string[]).join(", ")}` : " daily"}`;
      if (x.type === "event") return `on ${String(x.topic)}`;
      return "by hand";
    })
    .join(" or ");
  const a = (d.actions ?? []).map((x) => ACTIONS[String(x.type)]?.label.toLowerCase() ?? String(x.type)).join(", then ");
  return `${t || "by hand"} → ${a}`;
}

function Builder(props: {
  initial: Definition;
  enabled: boolean;
  routineNames: string[];
  onClose: () => void;
  onSave: (d: Definition, enabled: boolean) => Promise<void>;
}) {
  const [def, setDef] = useState<Definition>(() => ({
    device: "trigger",
    ...props.initial,
    // older or hand-written routines may leave lists out
    triggers: props.initial.triggers ?? [],
    conditions: props.initial.conditions ?? [],
    actions: props.initial.actions ?? [],
  }));
  const [enabled, setEnabled] = useState(props.enabled);
  const [mode, setMode] = useState<"visual" | "json">("visual");
  const [json, setJson] = useState("");
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const update = (k: "triggers" | "conditions" | "actions", i: number, v: Obj | null) => {
    const list = [...def[k]];
    if (v === null) list.splice(i, 1);
    else list[i] = v;
    setDef({ ...def, [k]: list });
  };
  const move = (i: number, dir: -1 | 1) => {
    const list = [...def.actions];
    const j = i + dir;
    if (j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    setDef({ ...def, actions: list });
  };

  const switchMode = (m: "visual" | "json") => {
    if (m === "json") setJson(JSON.stringify(def, null, 2));
    else {
      try {
        setDef(JSON.parse(json));
        setJsonError(null);
      } catch (e) {
        setJsonError(String(e));
        return;
      }
    }
    setMode(m);
  };

  const save = async () => {
    let d = def;
    if (mode === "json") {
      try {
        d = JSON.parse(json);
      } catch (e) {
        setJsonError(String(e));
        return;
      }
    }
    setSaving(true);
    await props.onSave(d, enabled);
    setSaving(false);
  };

  return (
    <Modal
      title={props.initial.name ? `Routine: ${props.initial.name}` : "New routine"}
      wide
      onClose={props.onClose}
      footer={
        <>
          <Toggle checked={enabled} onChange={setEnabled} label="Enabled" />
          <span className="grow" />
          <Button variant="ghost" onClick={props.onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={saving} onClick={() => void save()}>
            Save routine
          </Button>
        </>
      }
    >
      <Tabs
        value={mode}
        onChange={switchMode}
        tabs={[
          { id: "visual", label: "Builder" },
          { id: "json", label: "JSON" },
        ]}
      />
      {mode === "json" ? (
        <div className="stack">
          <textarea style={{ minHeight: 380 }} value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} aria-label="Routine JSON" />
          <ErrorNote error={jsonError} />
        </div>
      ) : (
        <div className="stack">
          <div className="form-grid">
            <Field label="Name">
              <input value={def.name} onChange={(e) => setDef({ ...def, name: e.target.value })} maxLength={60} placeholder="Movie time" />
            </Field>
            <Field label="Speak replies on">
              <select value={def.device ?? "trigger"} onChange={(e) => setDef({ ...def, device: e.target.value })}>
                <option value="trigger">The device that triggered it</option>
                <option value="all">Every device</option>
              </select>
            </Field>
          </div>

          <div className="section-label">Starts</div>
          {def.triggers.map((t, i) => (
            <Block key={i} kinds={TRIGGERS} value={t} onChange={(v) => update("triggers", i, v)}>
              <TriggerFields value={t} onChange={(v) => update("triggers", i, v)} />
            </Block>
          ))}
          <AddButton kinds={TRIGGERS} onAdd={(v) => setDef({ ...def, triggers: [...def.triggers, v] })} label="Add a trigger" />

          <div className="section-label">Only if (optional)</div>
          {def.conditions.map((c, i) => (
            <Block key={i} kinds={CONDITIONS} value={c} onChange={(v) => update("conditions", i, v)}>
              <ConditionFields value={c} onChange={(v) => update("conditions", i, v)} />
            </Block>
          ))}
          <AddButton kinds={CONDITIONS} onAdd={(v) => setDef({ ...def, conditions: [...def.conditions, v] })} label="Add a condition" />

          <div className="section-label">Then, in order</div>
          {def.actions.map((a, i) => (
            <Block key={i} kinds={ACTIONS} value={a} onChange={(v) => update("actions", i, v)} index={i + 1} onMove={(d) => move(i, d)}>
              <ActionFields value={a} onChange={(v) => update("actions", i, v)} routineNames={props.routineNames} />
            </Block>
          ))}
          <AddButton kinds={ACTIONS} onAdd={(v) => setDef({ ...def, actions: [...def.actions, v] })} label="Add an action" />
          <Note>
            “Run a voice command” and smart-home actions are handled locally; anything that would need Claude is skipped unless you allow it in
            JSON (<code>"allow_ai": true</code>).
          </Note>
        </div>
      )}
    </Modal>
  );
}

function Block(props: {
  kinds: Record<string, { label: string; make: () => Obj }>;
  value: Obj;
  onChange: (v: Obj | null) => void;
  children: React.ReactNode;
  index?: number;
  onMove?: (d: -1 | 1) => void;
}) {
  return (
    <div className="builder-block">
      <div className="builder-head">
        {props.index && <span className="step-no">{props.index}</span>}
        <select value={String(props.value.type)} onChange={(e) => props.onChange(props.kinds[e.target.value].make())} aria-label="Type">
          {Object.entries(props.kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {v.label}
            </option>
          ))}
        </select>
        <span className="grow" />
        {props.onMove && (
          <>
            <Button small variant="ghost" onClick={() => props.onMove!(-1)} aria-label="Move up">
              ↑
            </Button>
            <Button small variant="ghost" onClick={() => props.onMove!(1)} aria-label="Move down">
              ↓
            </Button>
          </>
        )}
        <Button small variant="ghost" onClick={() => props.onChange(null)} aria-label="Remove">
          ✕
        </Button>
      </div>
      {props.children}
    </div>
  );
}

function AddButton(props: { kinds: Record<string, { label: string; make: () => Obj }>; onAdd: (v: Obj) => void; label: string }) {
  return (
    <select
      value=""
      onChange={(e) => e.target.value && props.onAdd(props.kinds[e.target.value].make())}
      style={{ width: "auto", alignSelf: "flex-start" }}
      aria-label={props.label}
    >
      <option value="">+ {props.label}</option>
      {Object.entries(props.kinds).map(([k, v]) => (
        <option key={k} value={k}>
          {v.label}
        </option>
      ))}
    </select>
  );
}

function DayPicker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="row gap wrap">
      {DAYS.map((d) => (
        <label key={d} className="chip" style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
          <input type="checkbox" checked={value.includes(d)} onChange={(e) => onChange(e.target.checked ? [...value, d] : value.filter((x) => x !== d))} />
          {d}
        </label>
      ))}
      <span className="muted small">{value.length === 0 ? "(every day)" : ""}</span>
    </div>
  );
}

function TriggerFields({ value: t, onChange }: { value: Obj; onChange: (v: Obj) => void }) {
  if (t.type === "phrase")
    return (
      <Field label="Phrases (one per line)" hint="Matched after “Jarvis”. A routine phrase takes over a built-in command with the same words.">
        <textarea style={{ minHeight: 60, fontFamily: "inherit" }} value={(t.phrases as string[]).join("\n")} onChange={(e) => onChange({ ...t, phrases: e.target.value.split("\n") })} />
      </Field>
    );
  if (t.type === "time")
    return (
      <div className="stack">
        <Field label="Time (24-hour)">
          <input type="time" value={String(t.at)} onChange={(e) => onChange({ ...t, at: e.target.value })} style={{ width: 140 }} />
        </Field>
        <DayPicker value={(t.days as string[]) ?? []} onChange={(days) => onChange({ ...t, days })} />
      </div>
    );
  if (t.type === "event")
    return (
      <div className="form-grid">
        <Field label="Event" hint="e.g. alarm.stopped, timer.finished, device.connected, music.playing">
          <input value={String(t.topic)} onChange={(e) => onChange({ ...t, topic: e.target.value })} />
        </Field>
        <Field label="Only when (JSON, optional)" hint='e.g. {"reason": "dismissed"}'>
          <input
            defaultValue={JSON.stringify(t.match ?? {})}
            onBlur={(e) => {
              try {
                onChange({ ...t, match: JSON.parse(e.target.value || "{}") });
              } catch {
                /* keep previous */
              }
            }}
          />
        </Field>
      </div>
    );
  return <p className="muted small">Run it from this page or say “Jarvis, run the &lt;name&gt; routine”.</p>;
}

function ConditionFields({ value: c, onChange }: { value: Obj; onChange: (v: Obj) => void }) {
  if (c.type === "time_between")
    return (
      <div className="row gap">
        <input type="time" value={String(c.after)} onChange={(e) => onChange({ ...c, after: e.target.value })} style={{ width: 140 }} aria-label="After" />
        <span className="muted">to</span>
        <input type="time" value={String(c.before)} onChange={(e) => onChange({ ...c, before: e.target.value })} style={{ width: 140 }} aria-label="Before" />
      </div>
    );
  if (c.type === "days") return <DayPicker value={(c.days as string[]) ?? []} onChange={(days) => onChange({ ...c, days })} />;
  if (c.type === "device_online")
    return (
      <Field label="Device id">
        <input value={String(c.device_id ?? "")} onChange={(e) => onChange({ ...c, device_id: e.target.value })} placeholder="kitchen-dot" />
      </Field>
    );
  if (c.type === "music_playing")
    return <Toggle checked={c.value !== false} onChange={(v) => onChange({ ...c, value: v })} label={c.value !== false ? "Music is playing" : "Music is not playing"} />;
  return (
    <div className="form-grid">
      <Field label="Home Assistant entity">
        <input value={String(c.entity_id ?? "")} onChange={(e) => onChange({ ...c, entity_id: e.target.value })} placeholder="binary_sensor.front_door" />
      </Field>
      <Field label="State">
        <input value={String(c.state ?? "on")} onChange={(e) => onChange({ ...c, state: e.target.value })} />
      </Field>
    </div>
  );
}

function ActionFields({ value: a, onChange, routineNames }: { value: Obj; onChange: (v: Obj) => void; routineNames: string[] }) {
  const text = (label: string, key: string, placeholder = "") => (
    <Field label={label}>
      <input value={String(a[key] ?? "")} onChange={(e) => onChange({ ...a, [key]: e.target.value })} placeholder={placeholder} />
    </Field>
  );
  const num = (label: string, key: string, min: number, max: number) => (
    <Field label={label}>
      <input type="number" min={min} max={max} value={Number(a[key] ?? 0)} onChange={(e) => onChange({ ...a, [key]: Number(e.target.value) })} />
    </Field>
  );
  const day = (
    <Field label="Day">
      <select value={String(a.day ?? "today")} onChange={(e) => onChange({ ...a, day: e.target.value })}>
        <option value="today">Today</option>
        <option value="tomorrow">Tomorrow</option>
      </select>
    </Field>
  );
  switch (a.type) {
    case "say":
      return text("Words", "text", "Good morning, sir.");
    case "notify":
      return text("Announcement", "text", "Dinner is ready.");
    case "weather":
    case "agenda":
      return <div className="form-grid">{day}</div>;
    case "news":
      return (
        <div className="form-grid">
          <Field label="Category">
            <select value={String(a.category)} onChange={(e) => onChange({ ...a, category: e.target.value })}>
              {["general", "uk", "world", "technology", "ai", "gaming", "sport", "science"].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </Field>
          {num("Headlines", "count", 1, 10)}
        </div>
      );
    case "smarthome":
      return (
        <div className="form-grid">
          {text("Device or group", "target", "living room lights")}
          <Field label="Action">
            <select value={String(a.action)} onChange={(e) => onChange({ ...a, action: e.target.value })}>
              <option value="on">Turn on</option>
              <option value="off">Turn off</option>
              <option value="brightness">Set brightness</option>
            </select>
          </Field>
          {a.action === "brightness" && num("Brightness %", "value", 1, 100)}
        </div>
      );
    case "music":
      return text("What to play", "query", "Radio 4");
    case "volume":
      return num("Volume %", "level", 0, 100);
    case "timer":
      return (
        <div className="form-grid">
          {num("Seconds", "seconds", 1, 86400)}
          {text("Name (optional)", "name", "film")}
        </div>
      );
    case "wait":
      return num("Seconds (max 600)", "seconds", 0, 600);
    case "command":
      return text("Command", "text", "what's on my calendar tomorrow");
    case "quiet_mode":
      return (
        <Field label="Quiet mode" hint="No chimes, softer speech and no announcements until the morning. Alarms and timers still ring.">
          <select value={a.on === false ? "off" : "on"} onChange={(e) => onChange({ ...a, on: e.target.value === "on" })}>
            <option value="on">Turn on</option>
            <option value="off">Turn off</option>
          </select>
        </Field>
      );
    case "run_routine":
      return (
        <Field label="Routine">
          <select value={String(a.name ?? "")} onChange={(e) => onChange({ ...a, name: e.target.value })}>
            <option value="">Choose…</option>
            {routineNames.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </Field>
      );
    default:
      return null;
  }
}
