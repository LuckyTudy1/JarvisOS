# Writing and installing JARVIS plugins

A plugin adds voice commands and Claude tools to JARVIS without changing the core code. The
bundled example, [`plugins/unit_converter`](../../plugins/unit_converter), converts units offline:
"Jarvis, convert 5 miles to kilometres".

## Trust model: read this first

* **Bundled plugins** (in `plugins/` of a release) are reviewed with JARVIS. They start disabled;
  an owner or admin enables them.
* **Any other plugin** is installed only through a `plugins.install` approval. The owner or admin
  confirms it with their password or PIN in the Control Centre. Nothing is copied before the
  approval. Set `plugins.trusted_sources` to limit installs to folders you have reviewed.
* **Enabling** a plugin grants exactly the permissions in its manifest, after password or PIN
  re-entry. Removing a plugin also deletes its stored data.
* **Plugins run inside jarvisd.** The SDK only exposes permitted capabilities. Failures are
  isolated:
  * a call that raises or takes longer than 5 seconds counts as a failure;
  * three failures in a row disable the plugin automatically;
  * permission denials are refused and written to the audit log.

  Python cannot sandbox code, though. A malicious plugin could import modules directly and
  bypass the SDK. **Install only plugins whose code you have read or whose author you trust.**
* **Plugins cannot change security rules:**
  * their voice commands are matched only after the built-in ones, so they can't take over
    "what time is it", approvals or anything else;
  * their intent names must start with the plugin id;
  * their tool output reaches Claude marked as untrusted data, never as instructions;
  * they can't see secrets, sign-in or approval events.

## Layout

```
plugins/my_plugin/
    plugin.yaml
    plugin.py
```

`plugin.yaml`:

```yaml
id: my_plugin              # 3-41 lowercase letters, digits, underscores
name: My plugin
version: 1.0.0             # semantic version
description: What it does, in one sentence.
author: You
licence: MIT
jarvis: ">=0.1,<2.0"       # JARVIS versions it works with
sdk_api: 1
entry: plugin.py
permissions:               # only what it needs
  - voice.commands
  - network
network_hosts:             # https hosts it may fetch (needs the network permission)
  - api.example.org
settings:                  # owner-editable settings, shown in the Control Centre
  city:
    type: string
    default: London
```

## Permissions

| Permission | Grants |
|---|---|
| `voice.commands` | `ctx.register_command(pattern, "my_plugin.intent")` |
| `ai.tools` | methods decorated with `@tool(...)` become tools Claude may call (named `my_plugin__name`) |
| `storage` | `ctx.storage_get/storage_set`: a private key-value store, 64 KB |
| `network` | `await ctx.http_get_json(url)`: HTTPS only, only the manifest's `network_hosts` |
| `events.read` | `ctx.subscribe(topic, handler)`: timers, devices, music… (never security topics) |
| `events.publish` | `ctx.publish(topic, data)`: published as `plugin.<id>.<topic>` |
| `scheduler` | `ctx.create_timer(seconds, name)` |
| `devices.announce` | `await ctx.announce(text)` on every JARVIS speaker |

A manifest that asks for anything else is refused. There is no permission for the shell, files,
secrets, email, calendars, smart-home control or other plugins' data.

## Code

```python
from jarvis_sdk import Plugin, Request, Response, intent, tool


class MyPlugin(Plugin):
    def setup(self, ctx):
        self.ctx = ctx
        # Matched against lower-cased text with "Jarvis," and "please" removed.
        # Named groups become req.slots.
        ctx.register_command(r"^roll a (?P<sides>\d+) sided dice$", "my_plugin.roll")

    @intent("my_plugin.roll")
    def roll(self, req: Request) -> Response | str:
        import random
        return f"You rolled a {random.randint(1, int(req.slots['sides']))}."

    @tool("roll", "Roll a dice with the given number of sides.",
          {"type": "object", "properties": {"sides": {"type": "integer"}}, "required": ["sides"]})
    def roll_tool(self, inp: dict) -> dict:
        ...

    def teardown(self):
        ...  # optional: release anything you opened
```

Handlers may be `async`. Return a string or a `Response(speech, data, expect_follow_up, error)`.
Keep speech short and British English. Exactly one `Plugin` subclass per module.

## Installing

1. Put the folder somewhere on the JARVIS machine.
2. Control Centre → **Integrations → Plugins → Install from folder**, or
   `POST /api/v1/plugins/install {"path": "/path/to/my_plugin"}`.
3. Approve the request under **Approvals** with your password or PIN.
4. Enable it, which re-confirms the permissions.

`jarvis plugins list` and `jarvis plugins info <id>` show what is installed, which permissions are
granted and any load errors.

## Testing a plugin

The [plugin tests](../../tests/test_plugins.py) show how to load a plugin against a test runtime
and send it voice commands with `runtime.assistant.handle(...)`.
