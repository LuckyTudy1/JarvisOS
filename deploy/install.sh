#!/usr/bin/env bash
# Install or upgrade JARVIS OS on Debian 12+, Raspberry Pi OS (Bookworm, 64-bit) or Ubuntu 22.04+.
#
#   sudo deploy/install.sh               # install, start, and print the address
#   sudo deploy/install.sh --dry-run     # show what would happen, change nothing
#   sudo deploy/install.sh --device      # also run this machine's mic/speaker as a JARVIS device
#   sudo deploy/install.sh --device-only # only the mic/speaker agent, for a second room (no jarvisd)
#   sudo deploy/install.sh --no-voice    # no local speech engines (e.g. use a Wyoming server)
#   sudo deploy/install.sh --local-ai    # also the local AI model for everyday questions (~1.9 GB
#                                          download, and a build of llama.cpp: minutes on a PC, longer on a Pi)
#   sudo deploy/install.sh --yes         # don't ask before installing system packages
#
# What it does, all of it reversible with deploy/uninstall.sh:
#   * installs a few Debian packages (python3-venv, ffmpeg, libportaudio2, ca-certificates)
#   * creates a "jarvis" system user (no login shell, member of "audio")
#   * installs JARVIS into a virtual environment in /opt/jarvis
#   * keeps all data in /var/lib/jarvis (mode 0750)
#   * downloads the default speech models into /var/lib/jarvis/models
#   * with --local-ai: installs cmake and a compiler, builds llama-cpp-python, and downloads the
#     local AI model (checked against the SHA-256 of the evaluated file)
#   * installs and starts the jarvisd systemd service
# It does NOT open firewall ports, change SSH or other security settings, touch an Echo Dot, or
# store any account or API key. Running it again upgrades the installed version in place.
set -euo pipefail
# Don't inherit the caller's umask: 000 would make the installed code writable by every local user,
# and 077 would hide it from the jarvis service account.
umask 022

PREFIX=/opt/jarvis
DATA=/var/lib/jarvis
ETC=/etc/jarvis
PORT=8780
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DRY=0 YES=0 VOICE=1 DEVICE=0 START=1 HOST=1 LOCAL_AI=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --yes|-y) YES=1 ;;
    --no-voice) VOICE=0 ;;
    --device) DEVICE=1 ;;
    --device-only) DEVICE=1 HOST=0 VOICE=0 ;;
    --no-start) START=0 ;;
    --local-ai) LOCAL_AI=1 ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (see --help)" >&2; exit 2 ;;
  esac
done

say() { printf '\033[36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[33m!!\033[0m %s\n' "$*" >&2; }
die() { printf '\033[31mxx\033[0m %s\n' "$*" >&2; exit 1; }
run() {
  if [[ $DRY == 1 ]]; then printf '    would run: %s\n' "$*"; else "$@"; fi
}

# ------------------------------------------------------------------ checks
[[ $DRY == 1 || $EUID == 0 ]] || die "Run with sudo (or use --dry-run to see what would happen)."
[[ -f "$SRC/pyproject.toml" && -d "$SRC/backend/jarvis" ]] || die "Run this from a JARVIS OS source checkout ($SRC isn't one)."
[[ -f /etc/os-release ]] && . /etc/os-release
say "JARVIS OS $(sed -n 's/^version = "\(.*\)"/\1/p' "$SRC/pyproject.toml" | head -1) on ${PRETTY_NAME:-unknown Linux} ($(uname -m))"
command -v apt-get >/dev/null || die "This installer needs a Debian-based system (apt). See docs/deployment/ for Docker."
PY=$(command -v python3 || true)
[[ -n $PY ]] || die "python3 is missing: sudo apt install python3"
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or newer is needed (found $("$PY" -V))."
case "$(uname -m)" in
  x86_64|aarch64|arm64) ;;
  armv7l|armv6l)
    [[ $VOICE == 0 ]] || die "32-bit ARM has no builds of the local speech engines. Use 64-bit Raspberry Pi OS, or --no-voice." ;;
  *) warn "Untested architecture $(uname -m)." ;;
esac
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
[[ $VOICE == 0 ]] || (( mem_mb >= 1800 )) || warn "Only ${mem_mb} MB of RAM. Local speech recognition wants 2 GB or more; consider --no-voice."
if [[ $LOCAL_AI == 1 ]]; then
  [[ $HOST == 1 ]] || die "--local-ai is for the JARVIS computer, not --device-only."
  [[ "$(uname -m)" != armv* ]] || die "The local AI model needs a 64-bit system."
  (( mem_mb >= 5500 )) || warn "Only ${mem_mb} MB of RAM. The local AI model uses about 4 GB on top of JARVIS; 8 GB is recommended. With less, try the smaller SmolLM2 (docs/guides/local-ai.md)."
fi
need_mb=2500; [[ $VOICE == 0 ]] && need_mb=600
[[ $LOCAL_AI == 1 ]] && need_mb=$((need_mb + 2600))
free_mb=$(df -Pm "$(dirname "$PREFIX")" | awk 'NR==2 {print $4}')
(( free_mb >= need_mb )) || die "Need about $need_mb MB free in $(dirname "$PREFIX"); only ${free_mb} MB available."
SYSTEMD=1
[[ -d /run/systemd/system ]] || { SYSTEMD=0; warn "systemd isn't running (container?): the service won't be installed or started."; }

# ------------------------------------------------------------------ system packages
PKGS=(python3-venv ca-certificates)
[[ $HOST == 1 ]] && PKGS+=(ffmpeg)
[[ $DEVICE == 1 ]] && PKGS+=(libportaudio2)
[[ $LOCAL_AI == 1 ]] && PKGS+=(cmake build-essential python3-dev libgomp1)
missing=()
for p in "${PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
if (( ${#missing[@]} )); then
  say "System packages to install: ${missing[*]}"
  if [[ $YES == 0 && $DRY == 0 ]]; then
    read -r -p "Install them with apt? [y/N] " ok
    [[ $ok =~ ^[Yy] ]] || die "Stopped. Install them yourself and run this again."
  fi
  run apt-get update -q
  run env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${missing[@]}"
fi

# ------------------------------------------------------------------ user and directories
if ! id jarvis >/dev/null 2>&1; then
  say "Creating the jarvis system user"
  run useradd --system --user-group --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin jarvis
fi
getent group audio >/dev/null && run usermod -aG audio jarvis
[[ $HOST == 1 ]] && run install -d -o jarvis -g jarvis -m 0750 "$DATA"
run install -d -o root -g jarvis -m 0750 "$ETC"
run install -d -o root -g root -m 0755 "$PREFIX" "$PREFIX/bin"

# ------------------------------------------------------------------ the software
say "Installing JARVIS into $PREFIX/venv"
[[ -x $PREFIX/venv/bin/python ]] || run "$PY" -m venv "$PREFIX/venv"
run "$PREFIX/venv/bin/pip" install --quiet --upgrade pip
extras="" ; [[ $VOICE == 1 ]] && extras="voice-local"
[[ $DEVICE == 1 ]] && extras="${extras:+$extras,}device-audio"
if [[ $LOCAL_AI == 1 ]]; then
  extras="${extras:+$extras,}local-ai"
  say "Building llama.cpp for the local AI model (the slow part: 3 minutes on a 4-core PC, longer on a Raspberry Pi)"
fi
run "$PREFIX/venv/bin/pip" install --quiet --upgrade "$SRC${extras:+[$extras]}"
[[ $HOST == 1 ]] && run install -m 0755 "$SRC/scripts/fetch_models.py" "$PREFIX/bin/fetch_models.py"
run install -m 0644 "$SRC/README.md" "$PREFIX/README.md"
envs=(jarvis-device.env); [[ $HOST == 1 ]] && envs+=(jarvisd.env)
for f in "${envs[@]}"; do
  [[ -e $ETC/$f ]] || run install -o root -g jarvis -m 0640 "$SRC/deploy/systemd/$f.example" "$ETC/$f"
done

if [[ $HOST == 0 ]]; then
  : # the device agent needs no speech models: recognition runs on the JARVIS computer
elif [[ $VOICE == 1 ]]; then
  say "Fetching speech models (about 200 MB the first time)"
  if ! run runuser -u jarvis -- env JARVIS_DATA_DIR="$DATA" HOME="$DATA" "$PREFIX/venv/bin/python" "$PREFIX/bin/fetch_models.py"; then
    warn "Some models didn't download. JARVIS still starts; run this later as the jarvis user:"
    warn "  sudo -u jarvis JARVIS_DATA_DIR=$DATA $PREFIX/venv/bin/python $PREFIX/bin/fetch_models.py"
  fi
else
  say "Skipping local speech engines: set voice engines to 'wyoming' or 'disabled' in the Control Centre."
fi
if [[ $LOCAL_AI == 1 ]]; then
  say "Fetching the local AI model (about 1.9 GB)"
  if ! run runuser -u jarvis -- env JARVIS_DATA_DIR="$DATA" HOME="$DATA" "$PREFIX/venv/bin/python" "$PREFIX/bin/fetch_models.py" --local-ai --no-speech; then
    warn "The local AI model didn't download. JARVIS still starts; run this later as the jarvis user:"
    warn "  sudo -u jarvis JARVIS_DATA_DIR=$DATA $PREFIX/venv/bin/python $PREFIX/bin/fetch_models.py --local-ai --no-speech"
  fi
fi

# ------------------------------------------------------------------ service
if [[ $SYSTEMD == 1 ]]; then
  say "Installing the systemd service"
  [[ $HOST == 1 ]] && run install -m 0644 "$SRC/deploy/systemd/jarvisd.service" /etc/systemd/system/jarvisd.service
  [[ $DEVICE == 1 ]] && run install -m 0644 "$SRC/deploy/systemd/jarvis-device.service" /etc/systemd/system/jarvis-device.service
  run systemctl daemon-reload
  if [[ $START == 1 ]]; then
    if [[ $HOST == 1 ]]; then
      if systemctl is-active --quiet jarvisd; then run systemctl restart jarvisd; else run systemctl enable --now jarvisd; fi
    fi
    if [[ $DEVICE == 1 ]]; then
      if systemctl is-active --quiet jarvis-device; then run systemctl restart jarvis-device; else run systemctl enable --now jarvis-device; fi
    fi
  fi
fi

[[ $DRY == 1 ]] && { say "Dry run finished; nothing was changed."; exit 0; }
if [[ $HOST == 0 ]]; then
  cat <<EOF

The JARVIS device agent is installed on $(hostname).

  It finds the JARVIS computer on your network by itself (mDNS). If it can't, or your network
  blocks mDNS, set the address in /etc/jarvis/jarvis-device.env:
      JARVIS_DEVICE_ARGS="--controller ws://<jarvis-computer>:8780"
  and run: sudo systemctl restart jarvis-device

  Then approve "$(hostname)" in the Control Centre, on the Devices page, and give it a room.
  Logs: sudo journalctl -u jarvis-device -f
EOF
  exit 0
fi
if [[ $SYSTEMD == 1 && $START == 1 ]]; then
  say "Waiting for JARVIS to start"
  for _ in $(seq 60); do
    curl -fsS "http://127.0.0.1:$PORT/api/v1/health" >/dev/null 2>&1 && break
    sleep 1
  done
  curl -fsS "http://127.0.0.1:$PORT/api/v1/health" >/dev/null 2>&1 || die "jarvisd didn't come up. Look at: sudo journalctl -u jarvisd -n 50"
fi

host=$(hostname)
ip=$(hostname -I 2>/dev/null | awk '{print $1}')
cat <<EOF

JARVIS OS is installed.

  Control Centre:  http://${ip:-$host}:$PORT   (or http://$host.local:$PORT)
  Data:            $DATA   (back it up; it holds your settings and encrypted credentials)
  Logs:            sudo journalctl -u jarvisd -f
  Recovery:        sudo -u jarvis JARVIS_DATA_DIR=$DATA $PREFIX/venv/bin/jarvis-recovery status

First run: open the Control Centre and create the owner account. If you open it from another
computer you'll be asked for the one-time setup code, which is in the log:

  sudo journalctl -u jarvisd | grep -i "setup code"

Keep the Control Centre on your home network. For access from outside, use a VPN
(WireGuard, Tailscale); don't forward a router port to it.
EOF
