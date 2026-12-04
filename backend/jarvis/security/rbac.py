"""Role-based access control.

Roles are coarse household roles; permissions are fine-grained capability strings checked by
the API, the terminal interpreter, AI tools and plugins.
"""

from __future__ import annotations

from enum import Enum


class Role(str, Enum):  # noqa: UP042 - StrEnum changes str() output
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    CHILD = "child"
    GUEST = "guest"


PERMISSIONS: dict[str, str] = {
    "system.read": "View status, devices and diagnostics",
    "system.admin": "Restart services, run diagnostics that change state",
    "config.read": "Read settings",
    "config.write": "Change settings",
    "users.manage": "Create, edit and remove household users",
    "devices.read": "View devices",
    "devices.manage": "Approve, rename, restart and remove devices",
    "voice.use": "Use the voice assistant",
    "voice.train": "Run and edit voice training",
    "ai.use": "Ask Claude questions",
    "ai.configure": "Change Claude models, defaults and credentials",
    "scheduler.use": "Create and manage timers, alarms and reminders",
    "integrations.read": "View integration status",
    "integrations.manage": "Link and unlink accounts",
    "calendar.read": "Read calendar events",
    "email.read": "Read and summarise email",
    "email.send": "Send email (always also needs a fresh approval)",
    "smarthome.control": "Control approved smart-home devices",
    "music.control": "Control music playback",
    "automations.read": "View routines",
    "automations.manage": "Create and edit routines",
    "automations.toggle": "List routines and turn them on or off (also by voice)",
    "plugins.read": "View plugins",
    "plugins.manage": "Install, enable and remove plugins",
    "updates.read": "View versions and updates",
    "updates.manage": "Install updates, roll back, restore backups",
    "logs.read": "Read logs and audit trail",
    "terminal.use": "Use the JARVIS terminal (read-only commands)",
    "terminal.admin": "Use administrative terminal commands",
    "data.export": "Export all of the household's local data",
    "memories.manage": "View, add and forget things JARVIS was asked to remember",
    "data.delete": "Delete local data",
    "computer.control": "Control approved computer companion functions",
    "secrets.manage": "Store or remove credentials",
    "tasks.use": "Start, view and cancel background tasks",
}

_MEMBER = {
    "system.read", "config.read", "devices.read", "voice.use", "voice.train", "ai.use",
    "scheduler.use", "integrations.read", "smarthome.control", "music.control", "automations.read", "automations.toggle",
    "plugins.read", "updates.read", "terminal.use", "computer.control", "tasks.use", "memories.manage",
}
_CHILD = {"voice.use", "ai.use", "scheduler.use", "music.control", "smarthome.control", "system.read",
          "tasks.use"}
_GUEST = {"voice.use", "scheduler.use", "music.control"}

ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    Role.OWNER: frozenset(PERMISSIONS),
    Role.ADMIN: frozenset(PERMISSIONS),
    Role.MEMBER: frozenset(_MEMBER | {"automations.manage"}),
    Role.CHILD: frozenset(_CHILD),
    Role.GUEST: frozenset(_GUEST),
}

# Actions that always need an *independent* approval (dashboard/CLI confirmation or PIN),
# even for owners, and never on the strength of a voice command alone.
SENSITIVE_ACTIONS: dict[str, str] = {
    "email.send": "Send an email",
    "plugins.install": "Install a plugin",
    "permissions.change": "Change user permissions",
    "firmware.update": "Update device firmware",
    "updates.install": "Install a software update",
    "admin.command": "Run an administrative command",
    "files.modify": "Modify or delete important files",
    "secrets.read": "Reveal private account information",
    "computer.script": "Run an approved script on a computer",
    "data.delete": "Delete local data",
}


# Anyone who speaks to a JARVIS device. Voice is not authentication, so this pseudo-role is
# deliberately limited: no private data (calendar/email) unless the owner opts in with
# ``security.voice_personal_data``, and nothing administrative.
VOICE_ROLE = "voice"
VOICE_PERMISSIONS = frozenset({
    "voice.use", "voice.train", "ai.use", "scheduler.use", "music.control", "smarthome.control", "system.read",
    "tasks.use", "computer.control", "devices.read", "automations.toggle",
})
# The linked calendar and mailbox belong to whoever linked them. Owners and admins can read them;
# a member only if the owner names them in ``security.personal_data_users``; children and
# guests never. See ``JarvisRuntime.grants_for``.
PERSONAL_DATA_PERMISSIONS = frozenset({"calendar.read", "email.read"})
VOICE_PERSONAL_PERMISSIONS = PERSONAL_DATA_PERMISSIONS


def permissions_for(role: str | Role) -> frozenset[str]:
    if role == VOICE_ROLE:
        return VOICE_PERMISSIONS
    if role == VOICE_ROLE + "+personal":
        return VOICE_PERMISSIONS | VOICE_PERSONAL_PERMISSIONS
    try:
        return ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return frozenset()


def has_permission(role: str | Role, permission: str) -> bool:
    return permission in permissions_for(role)


def valid_role(role: str) -> bool:
    try:
        Role(role)
    except ValueError:
        return False
    return True
