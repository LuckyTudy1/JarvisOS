#!/usr/bin/env python3
"""Build signed JARVIS OS release packages.

    python scripts/release.py keygen --out ~/jarvis-signing
    python scripts/release.py build --version 0.2.0 --key ~/jarvis-signing/jarvis-release.key --out dist/
    python scripts/release.py index dist/ [--base-url https://example.org/jarvis/]
    python scripts/release.py verify dist/jarvis-os-0.2.0.tar.gz --keys ~/jarvis-signing

Point ``updates.source`` at the folder or https URL holding ``index.json`` and the packages.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jarvis.updates.package import (  # noqa: E402
    PackageError, build_package, generate_keypair, load_private_key, load_public_keys, verify_package, write_index)


def requirements() -> dict[str, str]:
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    out = {}
    for d in deps:
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*>=\s*([\d.]+)", d)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", type=Path, required=True)
    k.add_argument("--name", default="jarvis-release")
    b = sub.add_parser("build")
    b.add_argument("--version", required=True)
    b.add_argument("--key", type=Path, required=True)
    b.add_argument("--out", type=Path, default=ROOT / "dist")
    b.add_argument("--channel", choices=["stable", "beta"], default="stable")
    b.add_argument("--min-upgrade-from", default="0.1.0")
    b.add_argument("--notes", default="")
    i = sub.add_parser("index")
    i.add_argument("dist", type=Path)
    i.add_argument("--base-url", default="")
    v = sub.add_parser("verify")
    v.add_argument("package", type=Path)
    v.add_argument("--keys", type=Path, default=ROOT / "config" / "update-keys")
    a = p.parse_args()

    if a.cmd == "keygen":
        out = a.out.expanduser().resolve()
        if str(out).startswith(str(ROOT)):
            print("Refusing to write a private key inside the repository.", file=sys.stderr)
            return 2
        out.mkdir(parents=True, exist_ok=True)
        pem, pub = generate_keypair()
        key_path = out / f"{a.name}.key"
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
        (out / f"{a.name}.pub").write_text(f"# JARVIS OS release signing key\n{pub}\n")
        print(f"Private key: {key_path} (keep it secret and backed up)\nPublic key:  {out / (a.name + '.pub')}")
    elif a.cmd == "build":
        from jarvis.db_migrations import MIGRATIONS

        key = load_private_key(a.key.expanduser().read_bytes())
        pkg = build_package(ROOT, a.version, key, a.out, channel=a.channel, min_upgrade_from=a.min_upgrade_from,
                            notes=a.notes, requires=requirements(), schema=max(v for v, _ in MIGRATIONS))
        print(f"Built {pkg}")
    elif a.cmd == "index":
        print(f"Wrote {write_index(a.dist, a.base_url)}")
    elif a.cmd == "verify":
        try:
            res = verify_package(a.package, load_public_keys([a.keys.expanduser()]))
        except PackageError as exc:
            print(f"NOT VALID: {exc}", file=sys.stderr)
            return 1
        print(f"Valid: {res.manifest['version']}, {len(res.manifest['files'])} files, signed by {res.key_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
