"""Email: read summaries over IMAP; send over SMTP only after an independent approval.

Sign-in is either an app password (stored in the secret store as ``email.password``) or OAuth
(``email.auth = google`` or ``microsoft``, XOAUTH2 with the owner's own OAuth app). JARVIS never
asks for an account password by voice.

* Reading: unread count, senders and subjects of the newest messages. Bodies are not read out
  and are never sent to Claude.
* Sending: a voice or AI request only *drafts* the message. It is sent after the owner
  approves it in the Control Centre or CLI, re-entering their password or PIN.
"""

from __future__ import annotations

import asyncio
import email
import email.policy
import imaplib
import re
import smtplib
import ssl
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from typing import Any

from ..skills.base import Reply, SkillContext

PASSWORD_SECRET = "email.password"
OAUTH_HOSTS = {"google": ("imap.gmail.com", "smtp.gmail.com"),
               "microsoft": ("outlook.office365.com", "smtp.office365.com")}
ADDRESS_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class EmailError(Exception):
    pass


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:  # noqa: BLE001 - malformed headers are common
        return value


def _sender_name(from_header: str) -> str:
    name, addr = parseaddr(_decode(from_header))
    return (name or addr or "someone").strip().strip('"')[:80]


def xoauth2(user: str, token: str) -> str:
    return f"user={user}\x01auth=Bearer {token}\x01\x01"


class EmailService:
    name = "email"
    label = "Email"

    def __init__(self, rt):
        self.rt = rt
        self.drafts: dict[str, dict[str, Any]] = {}

    @property
    def cfg(self):
        return self.rt.config.integrations.email

    def _auth_mode(self) -> str:
        return self.cfg.auth

    def configured(self) -> bool:
        c = self.cfg
        if not c.imap_username:
            return False
        if c.auth == "password":
            return bool(c.imap_host and self.rt.secrets.has(PASSWORD_SECRET))
        oauth = getattr(self.rt, "oauth", None)
        return bool(oauth and oauth.connected(c.auth))

    def status(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "configured": self.configured(), "auth": self.cfg.auth,
                "account": self.cfg.imap_username, "can_send": bool(self._smtp_host())}

    def _imap_host(self) -> str:
        return self.cfg.imap_host or OAUTH_HOSTS.get(self.cfg.auth, (None, None))[0] or ""

    def _smtp_host(self) -> str | None:
        return self.cfg.smtp_host or OAUTH_HOSTS.get(self.cfg.auth, (None, None))[1]

    async def _token(self) -> str | None:
        if self.cfg.auth == "password":
            return None
        return await self.rt.oauth.access_token(self.cfg.auth)

    # ------------------------------------------------------------------ reading
    def _fetch_unread(self, token: str | None, limit: int) -> dict[str, Any]:
        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(self._imap_host(), self.cfg.imap_port, ssl_context=ctx, timeout=20) as m:
            if token:
                m.authenticate("XOAUTH2", lambda _: xoauth2(self.cfg.imap_username, token).encode())
            else:
                m.login(self.cfg.imap_username, self.rt.secrets.get(PASSWORD_SECRET) or "")
            m.select("INBOX", readonly=True)  # read-only: nothing is marked as read
            typ, data = m.search(None, "UNSEEN")
            ids = (data[0] or b"").split() if typ == "OK" else []
            messages = []
            for mid in reversed(ids[-limit:]):
                typ, parts = m.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if typ != "OK" or not parts or not isinstance(parts[0], tuple):
                    continue
                msg = email.message_from_bytes(parts[0][1], policy=email.policy.compat32)
                messages.append({"from": _sender_name(msg.get("From", "")),
                                 "subject": _decode(msg.get("Subject", "")).strip()[:150] or "no subject",
                                 "date": msg.get("Date")})
            return {"unread": len(ids), "messages": messages}

    async def unread(self) -> dict[str, Any]:
        if not self.configured():
            raise EmailError("No email account is linked.")
        token = await self._token()
        try:
            return await asyncio.to_thread(self._fetch_unread, token, self.cfg.max_messages)
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailError(f"I couldn't reach your email ({type(exc).__name__}).") from exc

    # ------------------------------------------------------------------ sending (approval only)
    def resolve_recipient(self, to: str) -> str | None:
        to = to.strip().lower()
        if ADDRESS_RE.match(to):
            return to
        contacts = {k.lower(): v for k, v in self.cfg.contacts.items()}
        return contacts.get(to) or contacts.get(re.sub(r"^(my|the)\s+", "", to))

    def _send_now(self, token: str | None, msg: EmailMessage) -> None:
        host = self._smtp_host()
        if not host:
            raise EmailError("No outgoing mail server is configured.")
        with smtplib.SMTP(host, self.cfg.smtp_port, timeout=20) as s:
            s.starttls(context=ssl.create_default_context())
            if token:
                s.ehlo()
                s.docmd("AUTH", "XOAUTH2 " + __import__("base64").b64encode(
                    xoauth2(self.cfg.imap_username, token).encode()).decode())
            else:
                s.login(self.cfg.imap_username, self.rt.secrets.get(PASSWORD_SECRET) or "")
            s.send_message(msg)

    def draft(self, to_address: str, subject: str, body: str, requested_by: str) -> dict[str, Any]:
        msg = EmailMessage()
        msg["From"] = formataddr((self.cfg.display_name or "", self.cfg.imap_username or ""))
        msg["To"] = to_address
        msg["Subject"] = subject[:150]
        msg.set_content(body[:5000])

        async def send() -> str:
            token = await self._token()
            await asyncio.to_thread(self._send_now, token, msg)
            self.rt.audit.record(requested_by, "email.sent", to_address, "ok")
            return f"Email to {to_address} sent."

        approval = self.rt.approvals.request(
            "email.send", f"Send an email to {to_address}: “{subject}”", requested_by, send,
            {"to": to_address, "subject": subject, "body": body[:2000]})
        return {"approval_id": approval.id, "to": to_address, "subject": subject}

    # ------------------------------------------------------------------ voice
    async def handle_intent(self, ctx: SkillContext) -> Reply:
        if ctx.intent.name == "email.check":
            try:
                res = await self.unread()
            except EmailError as exc:
                return Reply(str(exc), error=True)
            n = res["unread"]
            if n == 0:
                return Reply("You've no unread email.")
            msgs = res["messages"][:3]
            s = f"You have {n} unread email{'s' if n != 1 else ''}."
            if msgs:
                s += " " + " ".join(f"From {m['from']}: {m['subject']}." for m in msgs)
            return Reply(s, data={"unread": n})
        # email.draft: drafted only; sending needs an approval in the Control Centre
        to = self.resolve_recipient(ctx.slots.get("to", ""))
        if not to:
            return Reply(f"I don't have an email address for {ctx.slots.get('to')}. Add them to your email contacts "
                         "in the Control Centre.")
        body = ctx.slots.get("body", "").strip()
        subject = body[:60].rstrip(".,!?") or "Message from JARVIS"
        res = self.draft(to, subject[:1].upper() + subject[1:], body[:1].upper() + body[1:], ctx.principal.username)
        return Reply(f"I've drafted an email to {ctx.slots.get('to')}. It won't be sent until it's approved in the "
                     "Control Centre.", data=res)
