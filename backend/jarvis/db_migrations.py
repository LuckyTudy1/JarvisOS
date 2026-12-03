"""Database schema migrations. Append new (version, sql) tuples; never edit applied ones."""

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    password_hash TEXT,
    pin_hash TEXT,
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen TEXT,
    ip TEXT,
    user_agent TEXT
);
CREATE TABLE api_tokens (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_used TEXT,
    expires_at TEXT
);
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    result TEXT NOT NULL,
    details TEXT,
    ip TEXT
);
CREATE INDEX idx_audit_ts ON audit_log(ts);
CREATE TABLE logs (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    source TEXT NOT NULL,
    message TEXT NOT NULL,
    data TEXT
);
CREATE INDEX idx_logs_ts ON logs(ts);
CREATE TABLE kv (
    namespace TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (namespace, key)
);
CREATE TABLE schedules (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT,
    message TEXT,
    state TEXT NOT NULL,
    due_at TEXT,
    duration_seconds INTEGER,
    remaining_seconds INTEGER,
    recurrence TEXT,
    local_time TEXT,
    tz TEXT NOT NULL,
    sound TEXT,
    device_id TEXT,
    snooze_count INTEGER NOT NULL DEFAULT 0,
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_sched_state ON schedules(state, due_at);
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0,
    message TEXT,
    result TEXT,
    error TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE TABLE rooms (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    room TEXT,
    link TEXT NOT NULL,
    approved INTEGER NOT NULL DEFAULT 0,
    token_hash TEXT,
    software_version TEXT,
    hardware TEXT,
    capabilities TEXT,
    settings TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT
);
CREATE TABLE memories (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT,
    user_id INTEGER
);
CREATE TABLE training_examples (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    recognised TEXT NOT NULL,
    confirmed TEXT,
    outcome TEXT NOT NULL,
    source TEXT NOT NULL,
    is_test INTEGER NOT NULL DEFAULT 0,
    audio_path TEXT
);
CREATE TABLE vocabulary (
    id INTEGER PRIMARY KEY,
    phrase TEXT NOT NULL UNIQUE COLLATE NOCASE,
    kind TEXT NOT NULL DEFAULT 'term',
    pronunciation TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE corrections (
    id INTEGER PRIMARY KEY,
    heard TEXT NOT NULL UNIQUE COLLATE NOCASE,
    replacement TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE routines (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    enabled INTEGER NOT NULL DEFAULT 1,
    definition TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_run TEXT
);
CREATE TABLE routine_runs (
    id INTEGER PRIMARY KEY,
    routine_id INTEGER NOT NULL REFERENCES routines(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    trigger TEXT,
    status TEXT NOT NULL,
    log TEXT
);
CREATE TABLE plugins (
    id TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0,
    trusted INTEGER NOT NULL DEFAULT 0,
    granted_permissions TEXT,
    source TEXT,
    path TEXT,
    installed_at TEXT NOT NULL
);
CREATE TABLE integrations (
    id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    state TEXT,
    connected_at TEXT
);
CREATE TABLE update_history (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    from_version TEXT,
    to_version TEXT,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    notes TEXT
);
CREATE TABLE activity (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    summary TEXT NOT NULL,
    device_id TEXT
);
CREATE INDEX idx_activity_ts ON activity(ts);
CREATE TABLE ai_usage (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    latency_ms INTEGER
)
"""),
]
