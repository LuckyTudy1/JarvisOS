"""Signed release packages: build, verify and unpack.

A release is a ``.tar.gz`` holding::

    manifest.json   {"format", "name", "version", "channel", "min_upgrade_from", "schema", "requires",
                     "created", "notes", "files": {"payload/<path>": {"sha256", "size"}}}
    manifest.sig    base64 Ed25519 signature of the exact bytes of manifest.json
    payload/...     the release tree (backend/, cli/, plugins/, config/ ...)

Verification refuses anything not signed by a trusted key, any file whose hash or size differs
from the manifest, any file missing from or not listed in the manifest, and any archive member
that is not a plain file or directory or whose path could escape the target directory.
The private signing key never lives on a JARVIS device or in the repository.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from collections.abc import Iterable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

FORMAT = 1
MAX_PACKAGE_BYTES = 200 * 1024 * 1024
MAX_FILES = 20_000
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?$")
# What a release contains (relative to the repository root). Never data, secrets or caches.
RELEASE_ROOTS = ("backend/jarvis", "backend/jarvis_launcher", "cli/jarvis_cli", "companion/jarvis_companion",
                 "plugin-sdk/jarvis_sdk", "device/agent/jarvis_device", "plugins", "config", "deploy",
                 "pyproject.toml", "LICENSE", "README.md", "CHANGELOG.md")
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache", "node_modules", ".git"}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".db", ".enc", ".key", ".pem", ".wav")


class PackageError(Exception):
    pass


def version_tuple(v: str) -> tuple[int, int, int, int, str]:
    """Sortable: a pre-release sorts before its final release."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-(.+))?$", v or "")
    if not m:
        return (0, 0, 0, 0, "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if m.group(4) else 1, m.group(4) or "")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------- keys
def generate_keypair() -> tuple[bytes, str]:
    """Returns (private key PEM, public key as base64 raw bytes)."""
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    return pem, public_key_text(key.public_key())


def public_key_text(pub: Ed25519PublicKey) -> str:
    return base64.b64encode(pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def load_private_key(pem: bytes) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise PackageError("the signing key must be Ed25519")
    return key


def load_public_keys(directories: Iterable[Path]) -> dict[str, Ed25519PublicKey]:
    """``*.pub`` files holding one base64 raw Ed25519 public key (comments with #)."""
    keys: dict[str, Ed25519PublicKey] = {}
    for d in directories:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.pub")):
            lines = [ln.strip() for ln in f.read_text(encoding="utf-8").splitlines()
                     if ln.strip() and not ln.startswith("#")]
            try:
                raw = base64.b64decode(lines[0], validate=True)
                keys[f.stem] = Ed25519PublicKey.from_public_bytes(raw)
            except (IndexError, ValueError):
                continue
    return keys


# ---------------------------------------------------------------------- build
def collect_files(root: Path, roots: Iterable[str] = RELEASE_ROOTS) -> list[Path]:
    out: list[Path] = []
    for r in roots:
        p = root / r
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                rel = f.relative_to(root)
                if f.is_file() and not f.is_symlink() and not (set(rel.parts) & EXCLUDE_PARTS) \
                        and not f.name.endswith(EXCLUDE_SUFFIXES):
                    out.append(f)
    return out


def build_package(root: Path, version: str, private_key: Ed25519PrivateKey, out_dir: Path, *,
                  channel: str = "stable", min_upgrade_from: str = "0.0.0", notes: str = "",
                  requires: dict[str, str] | None = None, schema: int | None = None,
                  roots: Iterable[str] = RELEASE_ROOTS) -> Path:
    if not VERSION_RE.match(version):
        raise PackageError("version must look like 1.2.3 or 1.2.3-beta.1")
    files = collect_files(root, roots)
    manifest: dict[str, Any] = {
        "format": FORMAT, "name": "jarvis-os", "version": version, "channel": channel,
        "min_upgrade_from": min_upgrade_from, "schema": schema, "requires": requires or {},
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "notes": notes[:4000],
        "files": {f"payload/{f.relative_to(root).as_posix()}": {"sha256": sha256_file(f), "size": f.stat().st_size}
                  for f in files},
    }
    raw = json.dumps(manifest, indent=1, sort_keys=True).encode()
    sig = base64.b64encode(private_key.sign(raw))
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"jarvis-os-{version}.tar.gz"

    def add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
        info = tarfile.TarInfo(name)
        info.size, info.mtime, info.mode = len(data), int(time.time()), 0o644
        tar.addfile(info, io.BytesIO(data))

    with tarfile.open(target, "w:gz") as tar:
        add_bytes(tar, "manifest.json", raw)
        add_bytes(tar, "manifest.sig", sig)
        for f in files:
            info = tar.gettarinfo(str(f), f"payload/{f.relative_to(root).as_posix()}")
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with open(f, "rb") as fh:
                tar.addfile(info, fh)
    return target


def write_index(dist: Path, base_url: str = "") -> Path:
    """``index.json`` listing the packages in ``dist``. The index is a convenience; packages carry the
    signatures, and JARVIS never installs a version older than the one running."""
    releases = []
    for pkg in sorted(dist.glob("jarvis-os-*.tar.gz")):
        try:
            m = read_manifest(pkg)
        except PackageError:
            continue
        releases.append({"version": m["version"], "channel": m.get("channel", "stable"),
                         "file": (base_url.rstrip("/") + "/" if base_url else "") + pkg.name,
                         "sha256": sha256_file(pkg), "size": pkg.stat().st_size,
                         "notes": m.get("notes", "")[:1000], "created": m.get("created")})
    releases.sort(key=lambda r: version_tuple(r["version"]), reverse=True)
    target = dist / "index.json"
    target.write_text(json.dumps({"format": FORMAT, "releases": releases}, indent=2), encoding="utf-8")
    return target


# ---------------------------------------------------------------------- verify
def _check_member(member: tarfile.TarInfo) -> None:
    p = PurePosixPath(member.name)
    if p.is_absolute() or ".." in p.parts or member.name.startswith(("/", "\\")) or "\\" in member.name:
        raise PackageError(f"unsafe path in package: {member.name}")
    if not (member.isfile() or member.isdir()):
        raise PackageError(f"package contains a link or special file: {member.name}")


def read_manifest(package: Path) -> dict[str, Any]:
    try:
        with tarfile.open(package, "r:gz") as tar:
            f = tar.extractfile("manifest.json")
            if f is None:
                raise PackageError("manifest.json is missing")
            return json.loads(f.read(1 << 22))
    except (tarfile.TarError, KeyError, OSError, ValueError) as exc:
        raise PackageError(f"not a JARVIS release package: {exc}") from exc


@dataclass
class Verified:
    manifest: dict[str, Any]
    key_id: str
    package: Path


def verify_package(package: Path, keys: dict[str, Ed25519PublicKey]) -> Verified:
    """Checks signature, every file hash and the archive structure. Raises PackageError."""
    if not keys:
        raise PackageError("no trusted update keys are installed, so no update can be verified")
    if package.stat().st_size > MAX_PACKAGE_BYTES:
        raise PackageError("package is too large")
    try:
        with tarfile.open(package, "r:gz") as tar:
            members = tar.getmembers()
            if len(members) > MAX_FILES:
                raise PackageError("package has too many files")
            for m in members:
                _check_member(m)
            raw = tar.extractfile("manifest.json").read(1 << 22)  # type: ignore[union-attr]
            sig = base64.b64decode(tar.extractfile("manifest.sig").read(512).strip())  # type: ignore[union-attr]
            key_id = None
            for kid, key in keys.items():
                try:
                    key.verify(sig, raw)
                    key_id = kid
                    break
                except InvalidSignature:
                    continue
            if key_id is None:
                raise PackageError("the package signature does not match any trusted key")
            manifest = json.loads(raw)
            if manifest.get("format") != FORMAT or manifest.get("name") != "jarvis-os":
                raise PackageError("unsupported package format")
            if not VERSION_RE.match(str(manifest.get("version", ""))):
                raise PackageError("the package version is not valid")
            expected: dict[str, dict] = dict(manifest.get("files") or {})
            seen = set()
            for m in members:
                if m.isdir() or m.name in ("manifest.json", "manifest.sig"):
                    continue
                spec = expected.get(m.name)
                if spec is None:
                    raise PackageError(f"file not listed in the signed manifest: {m.name}")
                h = hashlib.sha256()
                fh = tar.extractfile(m)
                while chunk := fh.read(1 << 20):  # type: ignore[union-attr]
                    h.update(chunk)
                if h.hexdigest() != spec["sha256"] or m.size != spec["size"]:
                    raise PackageError(f"file was modified after signing: {m.name}")
                seen.add(m.name)
            missing = set(expected) - seen
            if missing:
                raise PackageError(f"package is missing {len(missing)} signed files")
    except (tarfile.TarError, KeyError, OSError, ValueError, AttributeError) as exc:
        raise PackageError(f"not a valid JARVIS release package: {exc}") from exc
    return Verified(manifest, key_id, package)


def unpack(verified: Verified, target: Path) -> None:
    """Extract the payload of an already verified package into ``target`` (which must not exist)."""
    if target.exists():
        raise PackageError(f"{target} already exists")
    partial = target.with_name(target.name + ".partial")
    if partial.exists():
        import shutil

        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    with tarfile.open(verified.package, "r:gz") as tar:
        for m in tar.getmembers():
            _check_member(m)
            if not m.name.startswith("payload/") or m.isdir():
                continue
            rel = PurePosixPath(m.name).relative_to("payload")
            dest = partial.joinpath(*rel.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            with open(dest, "wb") as out:
                out.write(src.read())  # type: ignore[union-attr]
    (partial / "release.json").write_text(json.dumps({k: v for k, v in verified.manifest.items() if k != "files"}
                                                     | {"key_id": verified.key_id}, indent=2), encoding="utf-8")
    partial.rename(target)
