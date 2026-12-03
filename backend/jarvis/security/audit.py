"""Append-only audit trail of security-relevant actions (always redacted)."""

from __future__ import annotations

import json
import logging

from ..db import Database, iso, utcnow
from .redact import redact

log = logging.getLogger("jarvis.audit")


class AuditLog:
    def __init__(self, db: Database):
        self.db = db

    def record(self, actor: str, action: str, target: str | None = None, result: str = "ok",
               details: dict | None = None, ip: str | None = None) -> None:
        clean = redact(details or {})
        self.db.insert("audit_log", {
            "ts": iso(utcnow()), "actor": actor, "action": action, "target": target, "result": result,
            "details": json.dumps(clean, default=str)[:4000], "ip": ip,
        })
        log.info("audit %s %s %s -> %s", actor, action, target or "", result)

    def query(self, limit: int = 200, action: str | None = None) -> list[dict]:
        if action:
            rows = self.db.query("SELECT * FROM audit_log WHERE action LIKE ? ORDER BY id DESC LIMIT ?",
                                 (action.replace("*", "%"), limit))
        else:
            rows = self.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            try:
                r["details"] = json.loads(r["details"] or "{}")
            except ValueError:
                pass
        return rows
