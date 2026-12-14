"""deploy/install.sh's checks, run as a dry run with stand-ins for the system's tools."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(shutil.which("apt-get") is None, reason="the installer needs a Debian-family system")


def dry_run(tmp_path: Path, arch: str) -> subprocess.CompletedProcess:
    """The installer with a `dpkg` that reports ``arch`` as the system's architecture."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    real = shutil.which("dpkg") or "/usr/bin/dpkg"
    fake = bin_dir / "dpkg"
    fake.write_text(f'#!/bin/sh\nif [ "$1" = --print-architecture ]; then echo {arch}; exit 0; fi\nexec {real} "$@"\n')
    fake.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": str(tmp_path)}
    return subprocess.run(["bash", str(ROOT / "deploy/install.sh"), "--dry-run"], env=env, capture_output=True,
                          text=True, timeout=60)


def test_a_32_bit_system_is_refused_even_under_a_64_bit_kernel(tmp_path):
    # 32-bit Raspberry Pi OS on a Pi 4 or 5: the kernel says aarch64, dpkg says armhf.
    result = dry_run(tmp_path, "armhf")
    assert result.returncode == 1
    assert "This is a 32-bit system (armhf)" in result.stderr
    assert "Raspberry Pi OS Lite (64-bit)" in result.stderr


@pytest.mark.parametrize("arch", ["arm64", "amd64"])
def test_64_bit_systems_go_ahead(tmp_path, arch):
    result = dry_run(tmp_path, arch)
    assert result.returncode == 0, result.stderr
    assert "32-bit" not in result.stderr
    assert "Dry run finished" in result.stdout
