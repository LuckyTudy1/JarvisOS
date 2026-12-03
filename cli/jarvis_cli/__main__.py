"""``jarvis`` command-line interface.

Every JARVIS command (``jarvis status``, ``jarvis timers list``, …) is executed by the
backend's restricted interpreter through the API, so the CLI and the dashboard terminal behave
identically. Only ``login``, ``logout``, ``setup`` and ``shell`` are handled locally.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from . import __version__
from .client import ApiError, JarvisClient, load_settings, save_settings

HISTORY = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "jarvis" / "history"


def _login(client: JarvisClient, username: str | None) -> int:
    username = username or input("Username: ")
    password = getpass.getpass("Password: ")
    try:
        res = client.post("/api/v1/auth/login", {"username": username, "password": password})
    except ApiError as exc:
        print(f"Login failed: {exc.detail}", file=sys.stderr)
        return 1
    settings = load_settings()
    settings.update({"url": client.url, "token": res["token"], "username": username})
    save_settings(settings)
    print(f"Logged in to {client.url} as {username}.")
    return 0


def _setup(client: JarvisClient) -> int:
    try:
        st = client.get("/api/v1/setup/status")
    except ApiError as exc:
        print(exc.detail, file=sys.stderr)
        return 1
    if not st.get("setup_required"):
        print("Setup is already complete. Use 'jarvis login'.")
        return 0
    code = st.get("setup_code") or input("Setup code (printed in the jarvisd log): ")
    username = input("Owner username: ")
    password = getpass.getpass("Owner password (10+ chars, mixed case, a digit): ")
    pin = getpass.getpass("Approval PIN, 4-8 digits (optional, Enter to skip): ") or None
    try:
        res = client.post("/api/v1/setup", {"setup_code": code, "username": username, "password": password, "pin": pin})
    except ApiError as exc:
        print(f"Setup failed: {exc.detail}", file=sys.stderr)
        return 1
    save_settings(load_settings() | {"url": client.url, "token": res["token"], "username": username})
    print(f"Owner account '{username}' created. You are logged in.")
    return 0


def _run(client: JarvisClient, command: str, fmt: str) -> int:
    try:
        res = client.exec(command, fmt)
    except ApiError as exc:
        if exc.status == 401:
            print("Not logged in (or session expired). Run: jarvis login", file=sys.stderr)
        elif exc.status == 0 and command.strip() in ("version", "jarvis version"):
            print(f"jarvis CLI v{__version__} (backend unreachable: {exc.detail})")
            return 0
        else:
            print(f"Error: {exc.detail}", file=sys.stderr)
        return 2
    out = res.get("output", "")
    print(out, file=sys.stdout if res.get("ok") else sys.stderr)
    return 0 if res.get("ok") else 1


def _shell(client: JarvisClient, fmt: str) -> int:
    try:
        import readline
    except ImportError:  # pragma: no cover - Windows without pyreadline
        readline = None
    commands: list[str] = []
    try:
        commands = [c["name"] for c in client.get("/api/v1/terminal/commands")]
    except ApiError as exc:
        print(f"Warning: {exc.detail}", file=sys.stderr)
    if readline:
        HISTORY.parent.mkdir(parents=True, exist_ok=True)
        try:
            readline.read_history_file(HISTORY)
        except OSError:
            pass
        readline.set_history_length(1000)

        def completer(text: str, state: int):
            line = readline.get_line_buffer().lstrip()
            options = [c for c in commands if c.startswith(line)]
            # complete the current word only
            prefix_words = len(line.split(" ")) - 1
            words = sorted({" ".join(c.split(" ")[prefix_words:prefix_words + 1]) for c in options})
            matches = [w for w in words if w.startswith(text)]
            return matches[state] if state < len(matches) else None

        readline.set_completer_delims(" ")
        readline.set_completer(completer)
        readline.parse_and_bind("tab: complete")
    print(f"JARVIS terminal ({client.url}). Type 'help', or 'exit' to leave.")
    try:
        while True:
            try:
                line = input("jarvis> ").strip()
            except EOFError:
                print()
                break
            if not line:
                continue
            if line in ("exit", "quit"):
                break
            _run(client, line, fmt)
    except KeyboardInterrupt:
        print()
    finally:
        if readline:
            try:
                readline.write_history_file(HISTORY)
            except OSError:
                pass
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="jarvis", add_help=False)
    parser.add_argument("--url")
    parser.add_argument("--format", choices=["text", "json", "yaml"], default="text")
    parser.add_argument("--username")
    known, rest = parser.parse_known_args(argv)
    client = JarvisClient(known.url)
    if not rest:
        return _shell(client, known.format)
    head = rest[0]
    if head in ("-h", "--help"):
        rest = ["help"]
    elif head == "login":
        return _login(client, known.username or (rest[1] if len(rest) > 1 else None))
    elif head == "logout":
        try:
            client.post("/api/v1/auth/logout")
        except ApiError:
            pass
        s = load_settings()
        s.pop("token", None)
        save_settings(s)
        print("Logged out.")
        return 0
    elif head == "setup":
        return _setup(client)
    elif head == "shell":
        return _shell(client, known.format)
    return _run(client, " ".join(_quote(a) for a in rest), known.format)


def _quote(arg: str) -> str:
    import shlex

    return shlex.quote(arg) if any(c.isspace() for c in arg) or not arg else arg


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
