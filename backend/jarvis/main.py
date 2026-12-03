"""``jarvisd`` - run the JARVIS OS host service."""

from __future__ import annotations

import argparse
import os
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jarvisd", description="JARVIS OS host service")
    parser.add_argument("--data-dir", type=Path, help="data directory (default: $JARVIS_DATA_DIR or ~/.local/share/jarvis)")
    parser.add_argument("--host", help="bind address (overrides server.host)")
    parser.add_argument("--port", type=int, help="port (overrides server.port)")
    parser.add_argument("--log-level", default=os.environ.get("JARVIS_LOG_LEVEL", "INFO"))
    args = parser.parse_args(argv)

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
    uvicorn.run(app, host=host, port=port, log_level=args.log_level.lower(), proxy_headers=False,
                access_log=False, ws_ping_interval=20, ws_ping_timeout=30)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
