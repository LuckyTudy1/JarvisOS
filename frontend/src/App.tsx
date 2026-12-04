import { lazy, ReactNode, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, Approval, Me } from "./api";
import { events, SessionContext, Toast, ToastContext, useApi, useEvents, useSession } from "./hooks";
import { Badge, Button, Icon, Loading } from "./components/ui";
import { ApprovalsDialog } from "./components/Approvals";
import { Login, Setup } from "./pages/Auth";

const Overview = lazy(() => import("./pages/Overview"));
const Devices = lazy(() => import("./pages/Devices"));
const Models = lazy(() => import("./pages/Models"));
const Voice = lazy(() => import("./pages/Voice"));
const Integrations = lazy(() => import("./pages/Integrations"));
const Automations = lazy(() => import("./pages/Automations"));
const Plugins = lazy(() => import("./pages/Plugins"));
const Terminal = lazy(() => import("./pages/Terminal"));
const Logs = lazy(() => import("./pages/Logs"));
const Updates = lazy(() => import("./pages/Updates"));
const Settings = lazy(() => import("./pages/Settings"));

interface Page {
  id: string;
  label: string;
  icon: string;
  perm: string;
  el: () => ReactNode;
}

const PAGES: Page[] = [
  { id: "overview", label: "Overview", icon: "overview", perm: "system.read", el: () => <Overview /> },
  { id: "devices", label: "Devices", icon: "devices", perm: "devices.read", el: () => <Devices /> },
  { id: "ai", label: "AI models", icon: "ai", perm: "system.read", el: () => <Models /> },
  { id: "voice", label: "Voice", icon: "voice", perm: "system.read", el: () => <Voice /> },
  { id: "integrations", label: "Integrations", icon: "integrations", perm: "integrations.read", el: () => <Integrations /> },
  { id: "automations", label: "Automations", icon: "automations", perm: "automations.read", el: () => <Automations /> },
  { id: "plugins", label: "Plugins", icon: "plugins", perm: "plugins.read", el: () => <Plugins /> },
  { id: "terminal", label: "Terminal", icon: "terminal", perm: "terminal.use", el: () => <Terminal /> },
  { id: "logs", label: "Logs", icon: "logs", perm: "logs.read", el: () => <Logs /> },
  { id: "updates", label: "Updates", icon: "updates", perm: "updates.read", el: () => <Updates /> },
  { id: "settings", label: "Settings", icon: "settings", perm: "system.read", el: () => <Settings /> },
];

function useHashRoute(): [string, (id: string) => void] {
  const read = () => location.hash.replace(/^#\/?/, "").split("/")[0] || "overview";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return [route, (id: string) => (location.hash = `#/${id}`)];
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [phase, setPhase] = useState<"loading" | "setup" | "login" | "ready">("loading");
  const [setupCode, setSetupCode] = useState<string | undefined>();
  const [toasts, setToasts] = useState<Toast[]>([]);

  const toast = useCallback((text: string, kind: Toast["kind"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, text, kind }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 7000 : 4000);
  }, []);

  const boot = useCallback(async () => {
    try {
      const s = await api.get<{ setup_required: boolean; setup_code?: string }>("/setup/status");
      if (s.setup_required) {
        setSetupCode(s.setup_code);
        setPhase("setup");
        return;
      }
      const m = await api.get<Me>("/auth/me");
      setMe(m);
      setPhase("ready");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setPhase("login");
      else {
        setPhase("login");
        toast(`Can't reach JARVIS: ${e instanceof Error ? e.message : e}`, "error");
      }
    }
  }, [toast]);

  useEffect(() => {
    void boot();
    const onUnauth = () => {
      setMe(null);
      setPhase("login");
    };
    window.addEventListener("jarvis:unauthorised", onUnauth);
    return () => window.removeEventListener("jarvis:unauthorised", onUnauth);
  }, [boot]);

  useEffect(() => {
    if (phase === "ready") events.start();
    else events.stop();
  }, [phase]);

  const session = useMemo(
    () =>
      me && {
        me,
        can: (p: string) => me.permissions.includes(p),
        signOut: async () => {
          try {
            await api.post("/auth/logout");
          } catch {
            /* already signed out */
          }
          setMe(null);
          setPhase("login");
        },
      },
    [me],
  );

  let body: ReactNode;
  if (phase === "loading") body = <Loading />;
  else if (phase === "setup") body = <Setup code={setupCode} onDone={boot} />;
  else if (phase === "login" || !session) body = <Login onDone={boot} />;
  else
    body = (
      <SessionContext.Provider value={session}>
        <Shell />
      </SessionContext.Provider>
    );

  return (
    <ToastContext.Provider value={toast}>
      {body}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.kind}`}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

function Shell() {
  const [route, go] = useHashRoute();
  const [live, setLive] = useState(events.connected);
  const [showApprovals, setShowApprovals] = useState(false);
  const approvals = useApi<{ pending: Approval[]; recent: Approval[] }>("/approvals", { poll: 30000, topics: ["approval."] });
  const ai = useApi<{ available: boolean; default_model: string | null; local?: { available: boolean; display_name: string } }>("/ai/status", {
    poll: 60000,
    topics: ["ai."],
  });
  const pending = approvals.data?.pending ?? [];

  useEffect(() => {
    events.onState = setLive;
    return () => {
      events.onState = null;
    };
  }, []);

  // A new approval request opens the dialog so it isn't missed.
  useEvents(["approval.updated"], (e) => {
    if (e.data.status === "pending") setShowApprovals(true);
  });

  return (
    <SessionShell
      route={route}
      go={go}
      live={live}
      pendingCount={pending.length}
      aiOk={ai.data?.available}
      localAi={ai.data?.local?.available ? ai.data.local.display_name : undefined}
      onApprovals={() => setShowApprovals(true)}
    >
      {showApprovals && <ApprovalsDialog approvals={approvals.data} reload={approvals.reload} onClose={() => setShowApprovals(false)} />}
    </SessionShell>
  );
}

// Quiet mode ("Jarvis, quiet mode", or a bedtime routine): shown while it is on, with a way to end it.
/** "Thinking…" in the top bar while any device's voice pipeline is working out an answer. */
function ThinkingBadge() {
  // device id -> when it started thinking (0: not thinking)
  const [since, setSince] = useState<Record<string, number>>({});
  const [, tick] = useState(0);
  useEffect(() => {
    // Straight from the event hub, not useEvents: its debounce would drop one device's update
    // when two arrive together.
    const unsub = events.subscribe((e) => {
      if (e.topic !== "voice.state" || typeof e.data.device_id !== "string") return;
      const id = e.data.device_id;
      setSince((b) => ({ ...b, [id]: e.data.state === "processing" ? Date.now() : 0 }));
    });
    const timer = window.setInterval(() => tick((n) => n + 1), 10000);
    return () => {
      unsub();
      window.clearInterval(timer);
    };
  }, []);
  // Answers time out after a minute, so anything older is a missed event (a dropped connection).
  if (!Object.values(since).some((t) => t > Date.now() - 120000)) return null;
  return (
    <Badge tone="thinking" title="JARVIS is working out an answer">
      <span className="row gap">
        <span className="dot dot-thinking" aria-hidden="true" />
        Thinking…
      </span>
    </Badge>
  );
}

function QuietBadge() {
  const quiet = useApi<{ on: boolean; until: string | null; ends_at: string }>("/assistant/quiet", { poll: 60000, topics: ["quiet."] });
  if (!quiet.data?.on) return null;
  return (
    <span className="row gap small">
      <Badge tone="info" title="No chimes, softer speech and no routine announcements. Alarms and timers still ring.">
        Quiet mode until {quiet.data.ends_at}
      </Badge>
      <Button variant="ghost" small onClick={() => void api.put("/assistant/quiet", { on: false }).then(quiet.reload)}>
        End
      </Button>
    </span>
  );
}

function SessionShell(props: {
  route: string;
  go: (id: string) => void;
  live: boolean;
  pendingCount: number;
  aiOk?: boolean;
  localAi?: string;
  onApprovals: () => void;
  children?: ReactNode;
}) {
  const { me, can, signOut } = useSession();
  const pages = PAGES.filter((p) => can(p.perm));
  const page = pages.find((p) => p.id === props.route) ?? pages[0];
  useEffect(() => {
    document.title = `${page?.label ?? "JARVIS"} · JARVIS Control Centre`;
  }, [page]);

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Main">
        <div className="brand">
          <div className="brand-ring" aria-hidden="true" />
          <div>
            <b>JARVIS</b>
            <span>Control Centre</span>
          </div>
        </div>
        <div className="nav">
          {pages.map((p) => (
            <a key={p.id} href={`#/${p.id}`} className={p.id === page?.id ? "on" : ""} aria-current={p.id === page?.id ? "page" : undefined}>
              <Icon name={p.icon} />
              <span className="label">{p.label}</span>
            </a>
          ))}
        </div>
        <div className="sidebar-foot">
          Runs on your network. Only what a request needs (a weather lookup, a Wikipedia check, a question for Claude if connected) goes out to
          the internet.
        </div>
      </nav>
      <div className="main">
        <header className="topbar">
          <span className="row gap small">
            <span className={`dot ${props.live ? "dot-ok" : "dot-bad"}`} />
            <span className="muted">{props.live ? "Live" : "Reconnecting…"}</span>
          </span>
          <span className="row gap small">
            {props.localAi && (
              <Badge tone="ok" title="Local model for everyday questions">
                Local AI ready
              </Badge>
            )}
            <Badge tone={props.aiOk ? "ok" : "dim"} title="Claude connection (optional)">
              Claude {props.aiOk ? "connected" : props.aiOk === false ? "not connected" : "…"}
            </Badge>
          </span>
          <QuietBadge />
          <ThinkingBadge />
          <span className="spacer" />
          <Button variant={props.pendingCount ? "primary" : "ghost"} small onClick={props.onApprovals} aria-label="Approvals">
            <span className="row gap">
              <Icon name="shield" size={15} /> Approvals{props.pendingCount ? ` (${props.pendingCount})` : ""}
            </span>
          </Button>
          <span className="muted small">
            {me.username} · {me.role}
          </span>
          <Button variant="ghost" small onClick={() => void signOut()}>
            Sign out
          </Button>
        </header>
        <main className="content" id="content">
          <Suspense fallback={<Loading />}>{page ? page.el() : <p>No pages available for your role.</p>}</Suspense>
        </main>
      </div>
      {props.children}
    </div>
  );
}
