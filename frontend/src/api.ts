// Thin client for the JARVIS REST API. Authentication uses the HttpOnly, SameSite=Strict session
// cookie set at sign-in, so no token is ever stored in browser storage.

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type Json = Record<string, unknown> | unknown[] | null;

async function request<T>(method: string, path: string, body?: unknown, raw?: BodyInit, contentType?: string): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  let payload: BodyInit | undefined = raw;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  } else if (raw !== undefined && contentType) {
    headers["Content-Type"] = contentType;
  }
  const res = await fetch(`/api/v1${path}`, { method, headers, body: payload, credentials: "same-origin" });
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const detail = (data as { detail?: unknown })?.detail;
    let message = typeof detail === "string" ? detail : res.statusText;
    if (Array.isArray(detail)) {
      message = detail.map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
    }
    // Only a missing or expired session carries WWW-Authenticate. A wrong password or PIN on a
    // confirmation prompt is also a 401, but must not sign the user out.
    if (res.status === 401 && res.headers.has("www-authenticate") && path !== "/auth/login" && path !== "/auth/me") {
      window.dispatchEvent(new CustomEvent("jarvis:unauthorised"));
    }
    throw new ApiError(res.status, message || `HTTP ${res.status}`);
  }
  return data as T;
}

export const api = {
  get: <T = Json>(path: string) => request<T>("GET", path),
  post: <T = Json>(path: string, body: unknown = {}) => request<T>("POST", path, body),
  put: <T = Json>(path: string, body: unknown = {}) => request<T>("PUT", path, body),
  patch: <T = Json>(path: string, body: unknown = {}) => request<T>("PATCH", path, body),
  del: <T = Json>(path: string, body?: unknown) => request<T>("DELETE", path, body),
  upload: <T = Json>(path: string, data: Blob, contentType: string) => request<T>("POST", path, undefined, data, contentType),
};

export type Reauth = { password?: string; pin?: string };

/** Security, server, plugin, device-link and update-source settings also need the password or PIN
 * (mirrors jarvis.config.SENSITIVE_SETTINGS). */
export const SENSITIVE_SETTINGS = [
  "security",
  "server",
  "plugins",
  "devices",
  "updates.source",
  "updates.channel",
  "integrations.homeassistant.allowed_entities",
  "integrations.homeassistant.blocked_domains",
];
export const isSensitiveConfig = (path: string) =>
  !path || SENSITIVE_SETTINGS.some((s) => path === s || path.startsWith(s + ".") || s.startsWith(path + "."));
export const setConfig = (path: string, value: unknown, cred?: Reauth) => api.patch("/config", { path, value, ...cred });

// ---------------------------------------------------------------- types (the parts the UI reads)
export interface User {
  id: number;
  username: string;
  display_name: string;
  role: string;
  disabled: boolean;
  created_at: string;
  has_pin: boolean;
}

export interface Me {
  user_id: number | null;
  username: string;
  role: string;
  kind: string;
  permissions: string[];
  user?: User;
}

export interface ServiceInfo {
  name: string;
  description: string;
  state: string;
  restarts: number;
  last_error: string | null;
  uptime_seconds: number | null;
  health: Record<string, unknown>;
}

export interface Status {
  product: string;
  version: string;
  uptime_seconds: number;
  host: string;
  platform: string;
  python: string;
  cpu_percent: number;
  cpu_count: number;
  memory: { total: number; used: number; percent: number };
  process_memory_rss: number;
  disk: { total: number; used: number; percent: number };
  timezone: string;
  services: ServiceInfo[];
  pending_approvals: number;
  scheduler?: { timers: number; alarms: number; reminders: number; ringing: number; next_alarm?: string | null };
  ai?: AiStatus;
  local_ai?: LocalAiStatus;
  [key: string]: unknown;
}

export interface AiStatus {
  provider: string;
  available: boolean;
  reason: string | null;
  default_model: string | null;
  credential_source: string | null;
  month_spend_usd: number;
  monthly_limit_usd: number;
  last_route: Record<string, unknown> | null;
  retention_notice?: string;
  local?: LocalAiStatus;
}

export interface LocalAiStatus {
  available: boolean;
  reason: string;
  enabled: boolean;
  model: string;
  display_name: string;
  default_model: string;
  model_size_mb: number | null;
  library_installed: boolean;
  loaded: boolean;
  load_seconds: number | null;
  threads: number;
  check_wikipedia: boolean;
  answer_big_questions: boolean;
  last: { latency_ms: number; first_words_ms: number | null; prompt_tokens: number; answer_tokens: number; used_wikipedia: boolean } | null;
}

export interface Model {
  id: string;
  family: string;
  display_name: string;
  released: string;
  context_tokens: number;
  max_output_tokens: number;
  price_in: number;
  price_out: number;
  thinking: string;
  effort_levels: string[];
  default_effort: string;
  source: string;
  lifecycle: string;
  tier: number;
  is_default: boolean;
}

export interface VoiceState {
  state: string;
  training_mode: boolean;
  ringing: unknown[];
  last_transcript: string | null;
  metrics: Record<string, number>;
  pending_confirmation: boolean;
}

export interface LiveDevice {
  id: string;
  name: string;
  room: string;
  link: string;
  online: boolean;
  capabilities: string[];
  volume: number;
  muted: boolean;
  listening: boolean;
  led_state: string;
  status_text?: string;
  software_version?: string;
  hardware?: Record<string, unknown>;
  led_history?: string[];
  audio_log?: { channel?: string; text?: string; kind?: string; ts?: number; [k: string]: unknown }[];
  voice?: VoiceState;
}

export interface Device {
  id: string;
  name: string;
  room: string | null;
  link: string;
  approved: number | boolean;
  software_version: string | null;
  capabilities: string[];
  first_seen: string;
  last_seen: string;
  online: boolean;
  live: LiveDevice | null;
  voice: VoiceState | null;
  settings?: { wake_threshold?: number } | null;
}

export interface Approval {
  id: string;
  action: string;
  summary: string;
  requested_by: string;
  status: string;
  created: number;
  expires: number;
  details: Record<string, unknown>;
  result?: unknown;
}

export interface JarvisEvent {
  topic: string;
  data: Record<string, unknown>;
  ts: number;
  source: string;
}

export interface Reply {
  speech: string;
  intent: string | null;
  data: Record<string, unknown>;
  error: boolean;
  level?: number;
  model?: string | null;
}
