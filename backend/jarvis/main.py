"""``jarvisd`` - run the JARVIS OS host service."""

from __future__ import annotations

import argparse
import faulthandler
import os
from pathlib import Path

RESTART_EXIT_CODE = 75  # EX_TEMPFAIL: "start me again"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jarvisd", description="JARVIS OS host service")
    parser.add_argument("--data-dir", type=Path, help="data directory (default: $JARVIS_DATA_DIR or ~/.local/share/jarvis)")
    parser.add_argument("--host", help="bind address (overrides server.host)")
    parser.add_argument("--port", type=int, help="port (overrides server.port)")
    parser.add_argument("--log-level", default=os.environ.get("JARVIS_LOG_LEVEL", "INFO"))
    args = parser.parse_args(argv)
    # If JARVIS hangs, systemd's watchdog stops it with SIGABRT: print where every thread was stuck
    # to the log first, so the hang can be fixed.
    faulthandler.enable()

    if args.data_dir:
        os.environ["JARVIS_DATA_DIR"] = str(args.data_dir)
    os.environ["JARVIS_LOG_LEVEL"] = args.log_level

    import uvicorn

    from .app import create_app
    from .runtime import JarvisRuntime

    rt = JarvisRuntime(args.data_dir)
    app = create_app(rt)
    host = args.host or rt.config.server.host
    port = args.port or rt.config.server.port
    rt.listen_port = port
    srv = rt.config.server
    tls = {}
    if srv.tls_certfile and srv.tls_keyfile:
        tls = {"ssl_certfile": srv.tls_certfile, "ssl_keyfile": srv.tls_keyfile}
    elif srv.tls_certfile or srv.tls_keyfile:
        raise SystemExit("server.tls_certfile and server.tls_keyfile must be set together")
    config = uvicorn.Config(app, host=host, port=port, log_level=args.log_level.lower(), proxy_headers=False,
                            access_log=False, ws_ping_interval=20, ws_ping_timeout=30, **tls)
    server = uvicorn.Server(config)
    if os.environ.get("JARVIS_SUPERVISED") == "1":
        # systemd/Docker/jarvis-launch restart us; a graceful exit with EX_TEMPFAIL asks for that.
        def restart() -> None:
            server.should_exit = True

        rt.restart_handler = restart
    # Echo Dots holding EchoMuse credentials dial only wss:// (devices/echolink_tls.py).
    from .devices import echolink_tls

    extra = echolink_tls.make_server(rt, host, args.log_level.lower())
    if extra is None:
        server.run()
    else:
        import asyncio

        with asyncio.Runner(loop_factory=config.get_loop_factory()) as runner:
            runner.run(echolink_tls.serve_with(server, *extra))
    return RESTART_EXIT_CODE if rt.restart_reason and rt.restart_handler else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
