# Security

JARVIS listens in your home, holds keys to your accounts and can switch things on and off. This page says how it protects them, what you should do as the owner, and how to report a problem. The full analysis, with the test for every control, is the [security and privacy review](docs/reports/security-privacy-review.md).

## Supported versions

| Version | Security fixes |
|---|---|
| 0.1.x | Yes |

Only the latest release gets fixes. Updates keep your settings and data, so staying current costs nothing.

## Reporting a vulnerability

Please report it privately, not in a public issue: use **Report a vulnerability** on the repository's *Security* tab (`<repository URL>/security/advisories/new`). Include the version, what you did, what happened, and how bad you think it is.

Don't include real passwords, API keys, recordings or anyone's personal data in a report. A fix will come as a signed update, with a CHANGELOG entry that says what was wrong once users have had a chance to update.

## How JARVIS protects your home

- **Local by default.** The Control Centre, the API and device links accept only your home network and the computer itself. Don't forward a port to JARVIS from the internet.
- **People, not voices, are trusted.** Five roles (owner, admin, member, child, guest) decide what each person can do. A voice is never proof of who is speaking: anyone near a microphone gets a limited set of permissions, with no private data, settings or approvals.
- **Sensitive actions need your password or PIN**, entered in the Control Centre or on the command line: sending email, reading someone's calendar or mailbox, installing plugins, changing users or permissions, updating, restoring backups, deleting data, approving new devices.
- **Credentials are encrypted** (Fernet) and never shown again after you enter them. Logs mask passwords, tokens and keys.
- **The AI has no shell.** The local AI model has no tools at all: it only writes text. Claude can act only through JARVIS's own tools, which check permissions in code. Web pages, emails and plugin output are passed to either model as untrusted data, and nothing they say can grant a permission.
- **Dangerous devices are off limits.** Home Assistant devices must be on your allow-list. Locks, alarm panels and sirens can never be controlled.
- **Updates are signed** (Ed25519) and checked before anything is unpacked. A release that keeps failing to start is rolled back.
- **The Echo Dot is never changed by JARVIS.** It contains no unlock, flashing or exploit tool.

## What you should do as the owner

1. **Use a strong password and a PIN** nobody else knows. Give everyone else the lowest role that works for them.
2. **Turn on HTTPS** if other people use your home network ([how](docs/deployment/linux-host.md#https-optional)). Without it, someone on the network could read a password as it's sent.
3. **Keep backups private.** A backup contains the key to your stored credentials.
4. **Install only plugins you trust.** Plugins are limited to the features they declare, but they aren't sandboxed.
5. **Don't store secrets as memories.** Memories are shared with the household and sent to Claude. JARVIS refuses passwords, PINs and card numbers, but can't spot every private fact.
6. **Keep the computer updated**, and JARVIS too.
7. **Set a Claude spending limit** you're comfortable with (US$1 a month by default), because anyone near a microphone can ask Claude questions. The local AI model costs nothing to use.
8. **Don't trust the local AI model on anything important.** It is small, and is sometimes confidently wrong.

## Known limitations

No two-factor sign-in; plugins run inside JARVIS; the local AI model is sometimes wrong, and runs llama.cpp (native code); plain HTTP unless you add a certificate; the Echo Dot's link is unencrypted without HTTPS, and its kernel is old; Wyoming speech servers have no authentication. The full list, with plans, is in the [security review](docs/reports/security-privacy-review.md#residual-risks) and [ROADMAP.md](ROADMAP.md#known-limitations).

The review was carried out as part of development. It is not an independent audit or penetration test, and doesn't cover real Echo Dot hardware or a real Claude key.

## Checking it yourself

```bash
.venv/bin/python -m pytest -q
```

```bash
scripts/security_check.sh
```

The second runs bandit, pip-audit and npm audit in a throwaway environment. See [CONTRIBUTING.md](CONTRIBUTING.md) to set up `.venv`.
