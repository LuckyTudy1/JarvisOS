import { FormEvent, useState } from "react";
import { api, Device, LiveDevice, Reply } from "../api";
import { fmtTime, useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Confirm, Empty, ErrorNote, Field, KeyValue, Loading, Modal, Note, PageHeader, ReauthDialog, StateBadge, Thinking, Toggle, voiceStateLabel } from "../components/ui";

const LINK_LABELS: Record<string, string> = {
  echomuse: "Echo Dot (EchoMuse)",
  native: "JARVIS device agent",
  simulated: "Software simulator",
};

export default function Devices() {
  const { can } = useSession();
  const devices = useApi<Device[]>("/devices", { poll: 10000, topics: ["device."] });
  const echolink = useApi<{ echolink?: { linked: string[]; pending: string[] } }>("/status", { topics: ["device."] });
  const [editing, setEditing] = useState<Device | null>(null);
  const [token, setToken] = useState<{ device_id: string; token: string; note: string } | null>(null);
  const [removing, setRemoving] = useState<Device | null>(null);
  const [approving, setApproving] = useState<Device | null>(null);
  const { run } = useAction();
  const manage = can("devices.manage");
  const list = devices.data ?? [];
  const pending = list.filter((d) => !d.approved);

  return (
    <>
      <PageHeader
        title="Devices"
        subtitle="Echo Dots running emOS + EchoMuse, JARVIS device agents and the software simulator. New devices wait for your approval before they can listen or speak."
      />
      <ErrorNote error={devices.error} />
      {pending.length > 0 && manage && (
        <Note tone="warn">
          {pending.length} new device{pending.length > 1 ? "s are" : " is"} waiting for approval. Approve only devices you recognise.
        </Note>
      )}
      <div className="grid grid-2 mt">
        {devices.loading && !devices.data ? (
          <Loading />
        ) : list.length === 0 ? (
          <Card className="span-all">
            <Empty>
              No devices yet. Start the simulator below, run <code>jarvis-device</code> on a Raspberry Pi, or follow the Echo Dot guide
              (docs/deployment/echo-dot-2.md).
            </Empty>
          </Card>
        ) : (
          list.map((d) => (
            <Card
              key={d.id}
              title={
                <span className="row gap">
                  <span className={`dot ${d.online ? "dot-ok" : "dot-dim"}`} />
                  {d.name}
                </span>
              }
              subtitle={`${d.room || "No room"} · ${LINK_LABELS[d.link] ?? d.link}`}
              actions={
                manage && (
                  <>
                    {!d.approved && (
                      <Button small variant="primary" onClick={() => setApproving(d)}>
                        Approve
                      </Button>
                    )}
                    <Button small variant="ghost" onClick={() => setEditing(d)}>
                      Edit
                    </Button>
                  </>
                )
              }
            >
              <DeviceBody device={d} />
              {manage && (
                <div className="row gap wrap mt">
                  <Button small disabled={!d.online} onClick={() => void run(() => api.post(`/devices/${d.id}/identify`), "Identifying")}>
                    Identify
                  </Button>
                  {d.link !== "simulated" && (
                    <Button
                      small
                      onClick={() =>
                        void run(() => api.post<{ device_id: string; token: string; note: string }>(`/devices/${d.id}/token`)).then((t) => t && setToken(t))
                      }
                    >
                      Issue link token
                    </Button>
                  )}
                  <Button small variant="danger" onClick={() => setRemoving(d)}>
                    Remove
                  </Button>
                </div>
              )}
            </Card>
          ))
        )}
      </div>

      {manage && <Announce devices={list} />}
      <Simulator />

      {echolink.data?.echolink && (
        <p className="muted small mt">
          Echo Link: {echolink.data.echolink.linked.length} linked, {echolink.data.echolink.pending.length} waiting. Devices find JARVIS with mDNS
          (<code>_emcontroller._tcp</code>).
        </p>
      )}

      {editing && <EditDevice device={editing} onClose={() => setEditing(null)} onSaved={devices.reload} />}
      {token && (
        <Modal title="Device link token" onClose={() => setToken(null)}>
          <div className="stack">
            <p>
              Token for <b>{token.device_id}</b>:
            </p>
            <pre className="json" style={{ userSelect: "all" }}>
              {token.token}
            </pre>
            <Note tone="warn">{token.note} Once the device has used it, it can't connect without it.</Note>
          </div>
        </Modal>
      )}
      {approving && (
        <ReauthDialog
          title={`Approve ${approving.name}`}
          description={`JARVIS will listen to this device's microphone and play answers on it. Approve only a device you recognise (${LINK_LABELS[approving.link] ?? approving.link}, ID ${approving.id}).`}
          confirmLabel="Approve"
          onClose={() => setApproving(null)}
          onConfirm={async (cred) => {
            const r = await run(() => api.patch(`/devices/${approving.id}`, { approved: true, ...cred }), "Approved");
            await devices.reload();
            if (!r) return false;
          }}
        />
      )}
      {removing && (
        <Confirm
          title={`Remove ${removing.name}?`}
          danger
          confirmLabel="Remove"
          onClose={() => setRemoving(null)}
          onConfirm={() => run(() => api.del(`/devices/${removing.id}`), "Removed").then(devices.reload)}
        >
          It is disconnected and forgotten. If it connects again it will need approval again.
        </Confirm>
      )}
    </>
  );
}

function wakeWordLabel(w: NonNullable<LiveDevice["wake_word"]>): string {
  switch (w.mode) {
    case "private":
      return "Heard on this device. Nothing is sent until it hears “Jarvis”.";
    case "waiting":
      return "Waiting for the device to say it is listening. Nothing is sent meanwhile.";
    case "button_only":
      return `Not available on this device${w.reason ? ` (${w.reason})` : ""}. The action button still works.`;
    case "streams":
      return "Heard by JARVIS on this computer. The microphone is sent here all the time.";
    case "off":
      return "Off. Use the action button.";
    default:
      return "No microphone";
  }
}

function DeviceBody({ device }: { device: Device }) {
  const live: LiveDevice | null = device.live;
  return (
    <div className="stack">
      <div className="row gap wrap">
        {!device.approved && <Badge tone="warn">awaiting approval</Badge>}
        <StateBadge state={device.online ? "online" : "offline"} />
        {live && <Badge tone="info">LED: {live.led_state}</Badge>}
        {live?.muted && <Badge tone="bad">microphones off</Badge>}
        {device.voice &&
          (device.voice.state === "processing" ? <Thinking /> : <Badge>{voiceStateLabel(device.voice.state)}</Badge>)}
      </div>
      <KeyValue
        items={[
          ["Volume", live ? `${live.volume}%` : "–"],
          ...(live?.wake_word ? [["Wake word", wakeWordLabel(live.wake_word)] as [string, string]] : []),
          ["Capabilities", (device.capabilities ?? []).join(", ") || "–"],
          ["Software", device.software_version || "–"],
          ["Last seen", device.online ? "now" : fmtTime(device.last_seen)],
          ...(device.voice?.last_transcript
            ? [["Last heard", device.voice.last_transcript === "(hidden)" ? "hidden: only owners and admins see what was said" : `“${device.voice.last_transcript}”`] as [string, string]]
            : []),
        ]}
      />
    </div>
  );
}

function EditDevice(props: { device: Device; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(props.device.name);
  const [room, setRoom] = useState(props.device.room ?? "");
  const own = props.device.settings?.wake_threshold;
  const [customWake, setCustomWake] = useState(own !== undefined);
  const [wake, setWake] = useState(own ?? 0.5);
  const { run, busy } = useAction();
  const save = async () => {
    const r = await run(
      () => api.patch(`/devices/${props.device.id}`, { name, room, wake_threshold: customWake ? wake : null }),
      "Saved",
    );
    if (r !== undefined) {
      props.onSaved();
      props.onClose();
    }
  };
  return (
    <Modal
      title={`Edit ${props.device.name}`}
      onClose={props.onClose}
      footer={
        <>
          <Button variant="ghost" onClick={props.onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={busy} onClick={() => void save()}>
            Save
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Name">
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
        </Field>
        <Field label="Room" hint="“Turn on the lights” said to this device means the lights in this room, when their names include the room’s name.">
          <input value={room} onChange={(e) => setRoom(e.target.value)} maxLength={60} />
        </Field>
        <Toggle checked={customWake} onChange={setCustomWake} label="Its own wake word sensitivity" />
        {customWake && (
          <Field
            label={`Wake threshold ${wake.toFixed(2)}`}
            hint="Lower wakes more easily (for a quiet voice or a far corner); higher means fewer false wakes (next to a TV). Otherwise the Voice page's setting applies."
          >
            <input type="range" min={0.2} max={0.9} step={0.05} value={wake} onChange={(e) => setWake(Number(e.target.value))} aria-label="Wake threshold for this device" />
          </Field>
        )}
      </div>
    </Modal>
  );
}

function Announce({ devices }: { devices: Device[] }) {
  const [text, setText] = useState("");
  const [target, setTarget] = useState("");
  const { run, busy } = useAction();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.post<{ devices: number }>("/devices/announce", { text, device_id: target || null }), (r) => `Announced on ${r.devices} device(s)`);
    if (r) setText("");
  };
  return (
    <Card title="Announce" className="mt-lg">
      <form className="row gap wrap" onSubmit={submit}>
        <input className="grow" style={{ minWidth: 240 }} value={text} onChange={(e) => setText(e.target.value)} placeholder="Dinner is ready" maxLength={500} />
        <select style={{ width: 200 }} value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Announce on">
          <option value="">All devices</option>
          {devices
            .filter((d) => d.online)
            .map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
        </select>
        <Button variant="primary" type="submit" disabled={busy || !text.trim()}>
          Announce
        </Button>
      </form>
    </Card>
  );
}

function Simulator() {
  const { can } = useSession();
  const sim = useApi<LiveDevice & { attached: boolean }>("/devices/simulator", { poll: 2000, topics: ["device.", "voice.", "music."] });
  const [text, setText] = useState("");
  const [replies, setReplies] = useState<Reply[]>([]);
  const { run, busy } = useAction();
  const manage = can("devices.manage");
  const attached = !sim.error && sim.data?.attached;

  const press = (button: string) => void run(() => api.post("/devices/simulator/button", { button })).then(sim.reload);
  const say = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.post<Reply>("/assistant/ask", { text, device_id: "simulator", speak: true }));
    if (r) {
      setReplies((x) => [r, ...x].slice(0, 6));
      setText("");
      void sim.reload();
    }
  };

  return (
    <Card
      title="Software simulator"
      className="mt-lg"
      subtitle="A virtual Echo Dot for testing without hardware. It behaves like a real device: LED ring, buttons, volume, mute and speech output."
      actions={
        !attached &&
        manage && (
          <Button variant="primary" small onClick={() => void run(() => api.post("/devices/simulator/attach"), "Simulator started").then(sim.reload)}>
            Start simulator
          </Button>
        )
      }
    >
      {!attached ? (
        <Empty>The simulator isn't running.</Empty>
      ) : (
        <div className="grid grid-2">
          <div className="row gap-lg wrap">
            <div className={`ring ring-${sim.data!.muted ? "muted" : sim.data!.led_state}`} aria-label={`LED ring: ${sim.data!.led_state}`}>
              <span className="mono small muted">{sim.data!.status_text || sim.data!.led_state}</span>
            </div>
            <div className="stack">
              <div className="row gap wrap">
                <Button small disabled={!manage} onClick={() => press("action")} title="Action button: talk / stop">
                  ● Action
                </Button>
                <Button small disabled={!manage} onClick={() => press("volume_down")}>
                  − Vol
                </Button>
                <Button small disabled={!manage} onClick={() => press("volume_up")}>
                  + Vol
                </Button>
                <Button small variant={sim.data!.muted ? "danger" : "default"} disabled={!manage} onClick={() => press("mute")}>
                  {sim.data!.muted ? "Unmute mics" : "Mute mics"}
                </Button>
              </div>
              <KeyValue
                items={[
                  ["Volume", `${sim.data!.volume}%`],
                  ["Voice", sim.data!.voice?.state ?? "–"],
                  ["Recent LEDs", (sim.data!.led_history ?? []).slice(-6).join(" → ") || "–"],
                ]}
              />
            </div>
          </div>
          <div className="stack">
            <form className="row gap" onSubmit={say}>
              <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Say to the simulator…" aria-label="Say to the simulator" />
              <Button type="submit" variant="primary" disabled={busy || !text.trim() || !can("voice.use")}>
                Say
              </Button>
            </form>
            <div className="list">
              {replies.map((r, i) => (
                <div className="list-item small" key={i}>
                  <span className="grow">{r.speech}</span>
                  <span className="muted">{r.intent}</span>
                </div>
              ))}
            </div>
            <div className="muted small">
              Audio played: {(sim.data!.audio_log ?? []).length} clip(s)
              {(sim.data!.audio_log ?? []).slice(-1).map((a, i) => (
                <span key={i}> · last {String(a.channel)} {String(a.seconds)}s</span>
              ))}
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
