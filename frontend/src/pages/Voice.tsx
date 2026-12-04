import { FormEvent, useEffect, useRef, useState } from "react";
import { api, setConfig } from "../api";
import { fmtTime, useAction, useApi, useSession } from "../hooks";
import { Badge, Button, Card, Empty, Field, KeyValue, Loading, Note, PageHeader, Tabs, Toggle } from "../components/ui";

interface Engine {
  engine: string;
  ok: boolean;
  detail: string;
}

interface VoiceStatus {
  engines: Record<"wake" | "asr" | "tts", Engine>;
  speech_output: boolean;
  wake_phrase: string;
  wake_threshold: number;
  pipelines: Record<string, { state: string; training_mode: boolean; last_transcript: string | null; metrics: Record<string, number> }>;
}

interface Training {
  stats: {
    examples: number;
    confirmed: number;
    corrected: number;
    rejected: number;
    test_phrases: { examples: number; right_first_time_percent: number | null; word_error_rate: number | null };
    misunderstood: { heard: string; meant: string; count: number }[];
    accuracy_percent: number | null;
    word_error_rate: number | null;
    corrections: number;
    vocabulary: number;
    training_completed: boolean;
    initial_training: boolean;
    note: string;
  };
  test_phrases: string[];
  examples: { id: number; ts: string; recognised: string; confirmed: string | null; outcome: string; source: string; is_test: number }[];
  speech_hidden?: boolean;
  corrections: { id: number; heard: string; replacement: string; count: number; enabled: number }[];
  vocabulary: { id: number; phrase: string; kind: string }[];
}

interface VoiceConfig {
  voice: {
    wake: { engine: string; threshold: number; min_frames: number; phrase: string; model: string };
    vad: { silence_ms: number; max_listen_seconds: number; mic_gain_db: number };
    asr: { engine: string; model: string; noise_reduction: boolean };
    tts: { engine: string; voice: string; speed: number; volume: number; pitch_semitones: number };
    sounds: { enabled: boolean; volume: number };
    response_length: string;
    personality: string;
    follow_up_seconds: number;
  };
  privacy: { retain_training_audio: boolean };
}

export default function Voice() {
  const [tab, setTab] = useState<"status" | "training" | "settings">("status");
  return (
    <>
      <PageHeader
        title="Voice"
        subtitle="Wake word, speech recognition and the British voice all run on this machine. Recordings are not kept unless you choose to keep training audio."
      />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "status", label: "Engines" },
          { id: "training", label: "Voice training" },
          { id: "settings", label: "Settings" },
        ]}
      />
      {tab === "status" && <Engines />}
      {tab === "training" && <TrainingPanel />}
      {tab === "settings" && <VoiceSettings />}
    </>
  );
}

function Engines() {
  const status = useApi<VoiceStatus>("/voice/status", { poll: 5000, topics: ["voice."] });
  const { can } = useSession();
  const [text, setText] = useState("Good evening, sir. All systems are running normally.");
  const { run, busy } = useAction();
  const audio = useRef<HTMLAudioElement>(null);
  const preview = async () => {
    const res = await run(async () => {
      const r = await fetch("/api/v1/voice/tts", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (!r.ok) throw new Error(`Preview failed (HTTP ${r.status})`);
      return { blob: await r.blob(), speech: r.headers.get("X-Is-Speech") === "true" };
    });
    if (res && audio.current) {
      audio.current.src = URL.createObjectURL(res.blob);
      void audio.current.play();
    }
  };
  if (!status.data) return <Loading />;
  const s = status.data;
  return (
    <div className="grid grid-3">
      {(["wake", "asr", "tts"] as const).map((k) => (
        <Card key={k} title={{ wake: "Wake word", asr: "Speech recognition", tts: "Speech output" }[k]}>
          <div className="stack">
            <div className="row gap">
              <Badge tone={s.engines[k].ok ? "ok" : "warn"}>{s.engines[k].ok ? "ready" : "unavailable"}</Badge>
              <span className="mono">{s.engines[k].engine}</span>
            </div>
            <p className="muted small">{s.engines[k].detail}</p>
            {k === "wake" && (
              <p className="small">
                Wake phrase “{s.wake_phrase}”, sensitivity threshold {s.wake_threshold}. Muting a device's microphones always stops wake detection.
              </p>
            )}
          </div>
        </Card>
      ))}
      <Card title="Preview the voice" className="span-2">
        <div className="row gap">
          <input value={text} onChange={(e) => setText(e.target.value)} maxLength={300} aria-label="Text to speak" />
          <Button variant="primary" disabled={busy || !can("voice.use")} onClick={() => void preview()}>
            Speak
          </Button>
        </div>
        <audio ref={audio} className="mt" controls style={{ width: "100%" }} />
        {!s.speech_output && <Note tone="warn">Speech output isn't available, so this plays a tone. Install the Piper voice (scripts/fetch_models.py).</Note>}
      </Card>
      <Card title="Devices">
        {Object.keys(s.pipelines).length === 0 ? (
          <Empty>No voice devices connected.</Empty>
        ) : (
          <div className="list">
            {Object.entries(s.pipelines).map(([id, p]) => (
              <div className="list-item" key={id}>
                <div className="grow">
                  <div>{id}</div>
                  <div className="muted small">{p.last_transcript === "(hidden)" ? "Last heard: hidden (only owners and admins see what was said)" : p.last_transcript ? `Last heard “${p.last_transcript}”` : "Nothing heard yet"}</div>
                </div>
                <Badge tone={p.state === "idle" ? "dim" : "info"}>{p.state}</Badge>
                {p.training_mode && <Badge tone="warn">training</Badge>}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

function TrainingPanel() {
  const { can } = useSession();
  const t = useApi<Training>("/voice/training", { topics: ["voice.training"] });
  const { run, busy } = useAction();
  const [heard, setHeard] = useState("");
  const [replacement, setReplacement] = useState("");
  const [phrase, setPhrase] = useState("");
  const [kind, setKind] = useState("term");
  const [fix, setFix] = useState<Record<number, string>>({});
  const train = can("voice.train");

  if (!t.data) return <Loading />;
  const s = t.data.stats;

  const addCorrection = async (e: FormEvent) => {
    e.preventDefault();
    if (await run(() => api.post("/voice/corrections", { heard, replacement }), "Correction added")) {
      setHeard("");
      setReplacement("");
      void t.reload();
    }
  };
  const addVocab = async (e: FormEvent) => {
    e.preventDefault();
    if (await run(() => api.post("/voice/vocabulary", { phrase, kind }), "Added")) {
      setPhrase("");
      void t.reload();
    }
  };

  return (
    <div className="grid grid-2">
      <Card title="How voice training works" className="span-all">
        <div className="stack">
          <p>
            Say <b>“Jarvis, start voice training”</b> to a device. Jarvis reads out what it heard and asks <b>“Did you say this?”</b>. Answer{" "}
            <b>“yes”</b> and it replies <b>“Okay, speech recognition updated.”</b>; answer <b>“no”</b> and it asks <b>“Sorry, what did you say?”</b>, then learns
            the correction. Say <b>“stop training”</b> to finish.
          </p>
          <Note>{s.note}</Note>
          <KeyValue
            items={[
              ["Examples", `${s.examples}: ${s.confirmed} right first time, ${s.corrected + s.rejected} misheard`],
              ["Misheard", `${s.corrected} corrected, ${s.rejected} given up on after three tries`],
              ["Recognised correctly", s.accuracy_percent == null ? "not measured yet" : `${s.accuracy_percent}%`],
              ["Word error rate", s.word_error_rate == null ? "not measured yet" : `${(s.word_error_rate * 100).toFixed(1)}%`],
              [
                "On the test phrases",
                s.test_phrases.examples === 0
                  ? "none read yet"
                  : `${s.test_phrases.right_first_time_percent}% right first time over ${s.test_phrases.examples}, word error rate ${(
                      (s.test_phrases.word_error_rate ?? 0) * 100
                    ).toFixed(1)}%`,
              ],
              ["Training completed", s.training_completed ? "yes" : "not yet"],
            ]}
          />
          {s.initial_training && (
            <Note tone="info">
              First-run training is on: devices start in training mode (a slow white pulse on the light ring). Say “Jarvis”, then any sentence, and JARVIS reads back
              what it heard. Say “Jarvis, stop voice training” to finish; it won't start by itself again.
            </Note>
          )}
        </div>
      </Card>

      <Card title="Test phrases" subtitle="Read these during training. JARVIS spots them and measures its accuracy on them separately.">
        <ol className="small" style={{ margin: 0, paddingLeft: 18 }}>
          {t.data.test_phrases.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ol>
      </Card>

      <Card title="Commonly misheard" subtitle="Words JARVIS heard wrongly, from examples that were corrected.">
        {t.data.speech_hidden ? (
          <p className="muted">Only owners and admins see what was said.</p>
        ) : s.misunderstood.length === 0 ? (
          <Empty>Nothing misheard yet.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Heard</th>
                <th>Meant</th>
                <th>Times</th>
              </tr>
            </thead>
            <tbody>
              {s.misunderstood.map((m) => (
                <tr key={`${m.heard}>${m.meant}`}>
                  <td>“{m.heard}”</td>
                  <td>“{m.meant}”</td>
                  <td>{m.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card title="Recent examples">
        {t.data.examples.length === 0 ? (
          <Empty>No training examples yet.</Empty>
        ) : t.data.speech_hidden ? (
          <p className="muted">
            {t.data.examples.length} recent example{t.data.examples.length === 1 ? "" : "s"}. Only owners and admins see what was said, and correct it.
          </p>
        ) : (
          <div className="list">
            {t.data.examples.slice(0, 15).map((ex) => (
              <div className="list-item small" key={ex.id}>
                <div className="grow">
                  <div>
                    heard “{ex.recognised}”{ex.confirmed && ex.confirmed !== ex.recognised && <> → “{ex.confirmed}”</>}
                  </div>
                  <div className="muted">
                    {fmtTime(ex.ts)} · {ex.source}
                  </div>
                  {train && ex.outcome !== "confirmed" && (
                    <div className="row gap mt">
                      <input
                        value={fix[ex.id] ?? ""}
                        placeholder="What was actually said"
                        onChange={(e) => setFix({ ...fix, [ex.id]: e.target.value })}
                        aria-label="Correct transcription"
                      />
                      <Button
                        small
                        disabled={!fix[ex.id]}
                        onClick={() => void run(() => api.post(`/voice/training/examples/${ex.id}/correct`, { text: fix[ex.id] }), "Corrected").then(t.reload)}
                      >
                        Correct
                      </Button>
                    </div>
                  )}
                </div>
                <Badge tone={ex.outcome === "confirmed" ? "ok" : ex.outcome === "corrected" ? "warn" : "dim"}>{ex.outcome}</Badge>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Corrections" subtitle="Applied to what is recognised, before Jarvis works out what you meant.">
        {train && (
          <form className="row gap wrap" onSubmit={addCorrection}>
            <input style={{ flex: 1, minWidth: 120 }} value={heard} onChange={(e) => setHeard(e.target.value)} placeholder="Heard (e.g. jarvis play radio for)" />
            <input style={{ flex: 1, minWidth: 120 }} value={replacement} onChange={(e) => setReplacement(e.target.value)} placeholder="Meant (radio 4)" />
            <Button type="submit" disabled={busy || !heard || !replacement}>
              Add
            </Button>
          </form>
        )}
        <div className="list mt">
          {t.data.corrections.length === 0 && <Empty>No corrections.</Empty>}
          {t.data.corrections.map((c) => (
            <div className="list-item small" key={c.id}>
              <span className="grow">
                “{c.heard}” → “{c.replacement}” <span className="muted">used {c.count}×</span>
              </span>
              {train && (
                <Button small variant="ghost" onClick={() => void run(() => api.del(`/voice/corrections/${c.id}`)).then(t.reload)}>
                  Remove
                </Button>
              )}
            </div>
          ))}
        </div>
      </Card>

      <Card title="Vocabulary" subtitle="Names and words given to speech recognition as hints (station names, rooms, people).">
        {train && (
          <form className="row gap wrap" onSubmit={addVocab}>
            <input style={{ flex: 2, minWidth: 140 }} value={phrase} onChange={(e) => setPhrase(e.target.value)} placeholder="e.g. Radio 4, Brighton, Siobhan" maxLength={80} />
            <select style={{ width: 120 }} value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind">
              {["term", "name", "place", "device", "other"].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            <Button type="submit" disabled={busy || !phrase}>
              Add
            </Button>
          </form>
        )}
        <div className="row gap wrap mt">
          {t.data.vocabulary.length === 0 && <Empty>No vocabulary hints.</Empty>}
          {t.data.vocabulary.map((v) => (
            <span key={v.id} className="chip" title={v.kind}>
              {v.phrase}
              {train && (
                <button
                  type="button"
                  className="btn-ghost"
                  style={{ background: "none", border: 0, color: "inherit", cursor: "pointer" }}
                  aria-label={`Remove ${v.phrase}`}
                  onClick={() => void run(() => api.del(`/voice/vocabulary/${v.id}`)).then(t.reload)}
                >
                  ✕
                </button>
              )}
            </span>
          ))}
        </div>
      </Card>

      {train && <TranscribeTest />}
    </div>
  );
}

function TranscribeTest() {
  const [result, setResult] = useState<{ text: string; confidence: number; latency_ms: number; engine: string } | null>(null);
  const { run, busy } = useAction();
  const upload = async (file: File) => {
    const r = await run(() => api.upload<{ text: string; confidence: number; latency_ms: number; engine: string }>("/voice/transcribe", file, "audio/wav"));
    if (r) setResult(r);
  };
  return (
    <Card title="Test recognition with a recording" subtitle="Upload a short WAV file. It is transcribed and discarded, never stored.">
      <input type="file" accept="audio/wav,.wav" disabled={busy} onChange={(e) => e.target.files?.[0] && void upload(e.target.files[0])} />
      {result && (
        <div className="mt">
          <p>“{result.text || "(nothing recognised)"}”</p>
          <p className="muted small">
            {result.engine} · confidence {result.confidence.toFixed(2)} · {result.latency_ms} ms on this machine
          </p>
        </div>
      )}
    </Card>
  );
}

function VoiceSettings() {
  const { can } = useSession();
  const cfg = useApi<VoiceConfig>(can("config.read") ? "/config" : null);
  const { run } = useAction();
  const [threshold, setThreshold] = useState<number | null>(null);
  useEffect(() => {
    if (cfg.data && threshold === null) setThreshold(cfg.data.voice.wake.threshold);
  }, [cfg.data, threshold]);
  if (!can("config.read")) return <Empty>Your role can't view settings.</Empty>;
  if (!cfg.data) return <Loading />;
  const v = cfg.data.voice;
  const write = can("config.write");
  const set = (path: string, value: unknown, msg = "Saved") => void run(() => setConfig(path, value), msg).then(cfg.reload);

  return (
    <div className="grid grid-2">
      <Card title="Wake word">
        <div className="stack">
          <Field
            label={`Sensitivity threshold: ${threshold?.toFixed(2)}`}
            hint="Lower wakes more easily (more false wakes); higher needs a clearer “Jarvis”. 0.5 is a good start."
          >
            <input
              type="range"
              min={0.2}
              max={0.9}
              step={0.05}
              value={threshold ?? v.wake.threshold}
              disabled={!write}
              onChange={(e) => setThreshold(Number(e.target.value))}
              onMouseUp={() => threshold != null && set("voice.wake.threshold", threshold, "Sensitivity saved")}
              onKeyUp={() => threshold != null && set("voice.wake.threshold", threshold, "Sensitivity saved")}
            />
          </Field>
          <Field label="Frames needed in a row" hint="Each frame is 80 ms. More frames, fewer false activations.">
            <select value={v.wake.min_frames} disabled={!write} onChange={(e) => set("voice.wake.min_frames", Number(e.target.value))}>
              {[1, 2, 3, 4, 5].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </Field>
          <Field label="Wake engine">
            <select value={v.wake.engine} disabled={!write} onChange={(e) => set("voice.wake.engine", e.target.value, "Wake engine saved; it reloads now")}>
              <option value="openwakeword">openWakeWord on this machine</option>
              <option value="device">On the device (EchoMuse)</option>
              <option value="wyoming">Wyoming server</option>
              <option value="disabled">Off (action button only)</option>
            </select>
          </Field>
        </div>
      </Card>
      <Card title="Listening">
        <div className="stack">
          <Field label={`End of speech after ${v.vad.silence_ms} ms of silence`}>
            <input type="range" min={400} max={2000} step={100} defaultValue={v.vad.silence_ms} disabled={!write} onMouseUp={(e) => set("voice.vad.silence_ms", Number((e.target as HTMLInputElement).value))} />
          </Field>
          <Field label="Keep listening for a follow-up (seconds)" hint="0 means say “Jarvis” again for each request.">
            <select value={v.follow_up_seconds} disabled={!write} onChange={(e) => set("voice.follow_up_seconds", Number(e.target.value))}>
              {[0, 4, 6, 8, 10].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </Field>
          <Toggle checked={v.asr.noise_reduction} disabled={!write} onChange={(x) => set("voice.asr.noise_reduction", x)} label="Noise reduction before recognition" />
        </div>
      </Card>
      <Card title="Jarvis's voice and manner">
        <div className="stack">
          <Field label={`Speaking speed ×${v.tts.speed}`}>
            <input type="range" min={0.7} max={1.4} step={0.05} defaultValue={v.tts.speed} disabled={!write} onMouseUp={(e) => set("voice.tts.speed", Number((e.target as HTMLInputElement).value))} />
          </Field>
          <Field label={`Pitch ${v.tts.pitch_semitones > 0 ? "+" : ""}${v.tts.pitch_semitones} semitones`} hint="Piper voice only.">
            <input type="range" min={-6} max={6} step={1} defaultValue={v.tts.pitch_semitones} disabled={!write} onMouseUp={(e) => set("voice.tts.pitch_semitones", Number((e.target as HTMLInputElement).value))} />
          </Field>
          <Field label={`Speech volume ${Math.round(v.tts.volume * 100)}%`} hint="Relative to music and chimes. The device's own volume is set on the Devices page.">
            <input type="range" min={0.2} max={1.5} step={0.05} defaultValue={v.tts.volume} disabled={!write} onMouseUp={(e) => set("voice.tts.volume", Number((e.target as HTMLInputElement).value))} />
          </Field>
          <Field label="Answer length">
            <select value={v.response_length} disabled={!write} onChange={(e) => set("voice.response_length", e.target.value)}>
              <option value="concise">Concise</option>
              <option value="normal">Normal</option>
              <option value="detailed">Detailed</option>
            </select>
          </Field>
          <Field label="Personality">
            <select value={v.personality} disabled={!write} onChange={(e) => set("voice.personality", e.target.value)}>
              <option value="professional">Professional</option>
              <option value="professional_witty">Professional, lightly witty</option>
              <option value="friendly">Friendly</option>
            </select>
          </Field>
          <p className="muted small">Voice model: {v.tts.voice} (Piper, British English).</p>
        </div>
      </Card>
      <Card title="Sounds and privacy">
        <div className="stack">
          <Toggle checked={v.sounds.enabled} disabled={!write} onChange={(x) => set("voice.sounds.enabled", x)} label="Chimes for wake, confirmation and errors" />
          <Toggle
            checked={cfg.data.privacy.retain_training_audio}
            disabled={!write}
            onChange={(x) => set("privacy.retain_training_audio", x)}
            label="Keep training recordings on this machine"
          />
          <p className="muted small">Off by default. Everyday voice audio is processed in memory and never written to disk.</p>
        </div>
      </Card>
    </div>
  );
}
