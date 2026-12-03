import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useApi } from "../hooks";
import { Card, PageHeader } from "../components/ui";

interface Line {
  kind: "in" | "out" | "err";
  text: string;
}

interface CommandInfo {
  name: string;
  summary: string;
  usage: string;
  category: string;
}

const HISTORY_KEY = "jarvis.terminal.history"; // commands only; never output

export default function Terminal() {
  const [lines, setLines] = useState<Line[]>([
    { kind: "out", text: "JARVIS restricted terminal. Type 'help' for commands. This is not a system shell." },
  ]);
  const [input, setInput] = useState("");
  const [history, setHistory] = useState<string[]>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(HISTORY_KEY) || "[]");
    } catch {
      return [];
    }
  });
  const [pos, setPos] = useState(-1);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const out = useRef<HTMLDivElement>(null);
  const inp = useRef<HTMLInputElement>(null);
  const commands = useApi<CommandInfo[]>("/terminal/commands");

  useEffect(() => {
    out.current?.scrollTo(0, out.current.scrollHeight);
  }, [lines]);

  const exec = async (cmd: string) => {
    const c = cmd.trim();
    if (!c) return;
    if (c === "clear") {
      setLines([]);
      return;
    }
    const h = [c, ...history.filter((x) => x !== c)].slice(0, 100);
    setHistory(h);
    sessionStorage.setItem(HISTORY_KEY, JSON.stringify(h));
    setPos(-1);
    setLines((l) => [...l, { kind: "in", text: c }]);
    setBusy(true);
    try {
      const r = await api.post<{ ok: boolean; output: string }>("/terminal/exec", { command: c });
      setLines((l) => [...l, { kind: r.ok ? "out" : "err", text: r.output }]);
    } catch (e) {
      setLines((l) => [...l, { kind: "err", text: e instanceof Error ? e.message : String(e) }]);
    } finally {
      setBusy(false);
      setSuggestions([]);
      inp.current?.focus();
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const c = input;
    setInput("");
    void exec(c);
  };

  const onKey = async (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowUp") {
      e.preventDefault();
      const p = Math.min(pos + 1, history.length - 1);
      if (history[p] !== undefined) {
        setPos(p);
        setInput(history[p]);
      }
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      const p = pos - 1;
      setPos(Math.max(p, -1));
      setInput(p >= 0 ? history[p] : "");
    } else if (e.key === "Tab") {
      e.preventDefault();
      const opts = await api.get<string[]>(`/terminal/complete?prefix=${encodeURIComponent(input)}`);
      if (opts.length === 1) setInput(opts[0] + " ");
      setSuggestions(opts.slice(0, 20));
    } else if (e.key === "l" && e.ctrlKey) {
      e.preventDefault();
      setLines([]);
    }
  };

  const byCat = (commands.data ?? []).reduce<Record<string, CommandInfo[]>>((acc, c) => {
    (acc[c.category] ||= []).push(c);
    return acc;
  }, {});

  return (
    <>
      <PageHeader
        title="Terminal"
        subtitle="The same commands as the `jarvis` command-line tool. Only these commands exist; there is no way to run programs or shell commands, and your role decides which ones you can use."
      />
      <div className="grid grid-3">
        <div className="span-2">
          <div className="term" onClick={() => inp.current?.focus()}>
            <div className="term-out" ref={out} role="log" aria-live="polite">
              {lines.map((l, i) => (
                <div key={i} className={`term-line ${l.kind === "err" ? "err" : ""}`}>
                  {l.kind === "in" ? (
                    <>
                      <span className="prompt">jarvis&gt; </span>
                      {l.text}
                    </>
                  ) : (
                    l.text
                  )}
                </div>
              ))}
              {busy && <div className="muted">…</div>}
            </div>
            {suggestions.length > 1 && (
              <div className="suggest">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    type="button"
                    className="chip"
                    onClick={() => {
                      setInput(s + " ");
                      setSuggestions([]);
                      inp.current?.focus();
                    }}
                  >
                    {s}
                  </button>
                ))}
              </div>
            )}
            <form className="term-in" onSubmit={submit}>
              <span className="prompt accent">jarvis&gt;</span>
              <input
                ref={inp}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => void onKey(e)}
                autoFocus
                spellCheck={false}
                autoComplete="off"
                aria-label="Command"
              />
            </form>
          </div>
          <p className="muted small mt">↑/↓ history · Tab completes · Ctrl+L clears. Command history is kept only for this browser tab.</p>
        </div>
        <Card title="Commands">
          <div className="stack" style={{ maxHeight: 520, overflowY: "auto" }}>
            {Object.entries(byCat).map(([cat, cmds]) => (
              <div key={cat}>
                <div className="section-label">{cat}</div>
                {cmds.map((c) => (
                  <div key={c.name} className="small" style={{ marginBottom: 6 }}>
                    <button type="button" className="chip" onClick={() => setInput(c.usage || c.name)} title={c.usage}>
                      {c.name}
                    </button>{" "}
                    <span className="muted">{c.summary}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </Card>
      </div>
    </>
  );
}
