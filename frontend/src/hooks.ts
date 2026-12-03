import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, ApiError, JarvisEvent, Me } from "./api";

export interface Loaded<T> {
  data: T | undefined;
  error: string | null;
  loading: boolean;
  reload: () => Promise<void>;
  setData: (d: T) => void;
}

/** GET a path, optionally polling, and reload when any of the given event topics arrive. */
export function useApi<T>(path: string | null, opts: { poll?: number; topics?: string[] } = {}): Loaded<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const pathRef = useRef(path);
  pathRef.current = path;

  const reload = useCallback(async () => {
    const p = pathRef.current;
    if (!p) return;
    try {
      const d = await api.get<T>(p);
      if (pathRef.current === p) {
        setData(d);
        setError(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLoading(!!path);
    void reload();
    if (!opts.poll || !path) return;
    const t = window.setInterval(() => {
      if (document.visibilityState === "visible") void reload();
    }, opts.poll);
    return () => window.clearInterval(t);
  }, [path, opts.poll, reload]);

  useEvents(opts.topics ?? [], () => void reload());
  return { data, error, loading, reload, setData };
}

// ---------------------------------------------------------------- live events (one WebSocket)
type Listener = (e: JarvisEvent) => void;

class EventHub {
  private ws: WebSocket | null = null;
  private listeners = new Set<Listener>();
  private retry = 1000;
  private stopped = true;
  connected = false;
  recent: JarvisEvent[] = [];
  onState: ((c: boolean) => void) | null = null;

  start() {
    if (!this.stopped) return;
    this.stopped = false;
    this.connect();
  }

  stop() {
    this.stopped = true;
    this.ws?.close();
    this.ws = null;
  }

  private connect() {
    if (this.stopped) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/api/v1/events`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 1000;
      this.connected = true;
      this.onState?.(true);
    };
    ws.onmessage = (m) => {
      try {
        const e = JSON.parse(m.data) as JarvisEvent;
        this.recent = [e, ...this.recent].slice(0, 200);
        this.listeners.forEach((l) => l(e));
      } catch {
        /* ignore malformed */
      }
    };
    ws.onclose = () => {
      this.connected = false;
      this.onState?.(false);
      if (!this.stopped) {
        window.setTimeout(() => this.connect(), this.retry);
        this.retry = Math.min(this.retry * 2, 30000);
      }
    };
  }

  subscribe(l: Listener): () => void {
    this.listeners.add(l);
    return () => {
      this.listeners.delete(l);
    };
  }
}

export const events = new EventHub();

/** Calls fn for events whose topic starts with any of the prefixes ("*" for all). */
export function useEvents(prefixes: string[], fn: (e: JarvisEvent) => void) {
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const key = prefixes.join("|");
  useEffect(() => {
    if (!key) return;
    const list = key.split("|");
    let timer: number | undefined;
    const unsub = events.subscribe((e) => {
      if (list.some((p) => p === "*" || e.topic.startsWith(p))) {
        // debounce bursts (e.g. many device updates)
        window.clearTimeout(timer);
        timer = window.setTimeout(() => fnRef.current(e), 150);
      }
    });
    return () => {
      unsub();
      window.clearTimeout(timer);
    };
  }, [key]);
}

// ---------------------------------------------------------------- session
export interface Session {
  me: Me;
  can: (perm: string) => boolean;
  signOut: () => Promise<void>;
}

export const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const s = useContext(SessionContext);
  if (!s) throw new Error("no session");
  return s;
}

// ---------------------------------------------------------------- toasts
export interface Toast {
  id: number;
  text: string;
  kind: "ok" | "error" | "info";
}

type ToastFn = (text: string, kind?: Toast["kind"]) => void;
export const ToastContext = createContext<ToastFn>(() => undefined);
export const useToast = () => useContext(ToastContext);

/** Wraps an async action: shows its error (or an optional success message) as a toast. */
export function useAction() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = useCallback(
    async <T,>(fn: () => Promise<T>, success?: string | ((r: T) => string)): Promise<T | undefined> => {
      setBusy(true);
      try {
        const r = await fn();
        if (success) toast(typeof success === "function" ? success(r) : success, "ok");
        return r;
      } catch (e) {
        toast(e instanceof ApiError || e instanceof Error ? e.message : String(e), "error");
        return undefined;
      } finally {
        setBusy(false);
      }
    },
    [toast],
  );
  return { run, busy };
}

// ---------------------------------------------------------------- formatting
export function fmtBytes(n: number | null | undefined): string {
  if (n == null) return "–";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${u[i]}`;
}

export function fmtDuration(s: number | null | undefined): string {
  if (s == null) return "–";
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m`;
  return `${Math.round(s)}s`;
}

const dtf = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Europe/London" });
const tf = new Intl.DateTimeFormat("en-GB", { timeStyle: "medium", timeZone: "Europe/London" });

export function fmtTime(v: string | number | null | undefined, timeOnly = false): string {
  if (v == null || v === "") return "–";
  const d = typeof v === "number" ? new Date(v < 1e12 ? v * 1000 : v) : new Date(v);
  if (isNaN(d.getTime())) return String(v);
  return timeOnly ? tf.format(d) : dtf.format(d);
}

/** Anthropic bills in US dollars; shown as such rather than inventing an exchange rate. */
export function fmtUsd(usd: number | null | undefined): string {
  if (usd == null) return "–";
  return `US$${usd.toFixed(usd < 1 ? 4 : 2)}`;
}
