#!/usr/bin/env bash
# Install or upgrade JARVIS OS on Debian 12+, 64-bit Raspberry Pi OS (Bookworm or Trixie) or Ubuntu 22.04+.
#
#   sudo deploy/install.sh               # install, start, and print the address
#   sudo deploy/install.sh --dry-run     # show what would happen, change nothing
#   sudo deploy/install.sh --device      # also run this machine's mic/speaker as a JARVIS device
#   sudo deploy/install.sh --device-only # only the mic/speaker agent, for a second room (no jarvisd)
#   sudo deploy/install.sh --device-desktop  # the mic/speaker agent in your desktop session instead,
#                                        # so it can use a Bluetooth speaker such as an Amazon Echo
#   sudo deploy/install.sh --no-voice    # no local speech engines (e.g. use a Wyoming server)
#   sudo deploy/install.sh --yes         # don't ask before installing system packages
#
# What it does, all of it reversible with deploy/uninstall.sh:
#   * installs a few Debian packages (python3-venv, ffmpeg, libportaudio2, ca-certificates)
#   * creates a "jarvis" system user (no login shell, member of "audio")
#   * installs JARVIS into a virtual environment in /opt/jarvis
#   * keeps all data in /var/lib/jarvis (mode 0750)
#   * downloads the default speech models into /var/lib/jarvis/models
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
DRY=0 YES=0 VOICE=1 DEVICE=0 START=1 HOST=1 DESKTOP=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --yes|-y) YES=1 ;;
    --no-voice) VOICE=0 ;;
    --device) DEVICE=1 ;;
    --device-only) DEVICE=1 HOST=0 VOICE=0 ;;
    --device-desktop) DEVICE=1 DESKTOP=1 ;;
    --no-start) START=0 ;;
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
# The system's python3 if it is new enough, otherwise a newer one installed alongside it.
# (Ubuntu 22.04's python3 is 3.10: "sudo apt install python3.11 python3.11-venv" gives it one.)
PY="" VENV_PKG=python3-venv
for cand in python3 python3.13 python3.12 python3.11; do
  p=$(command -v "$cand" || true)
  if [[ -n $p ]] && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PY=$p
    [[ $cand == python3 ]] || VENV_PKG="$cand-venv"
    break
  fi
done
[[ -n $PY ]] || die "Python 3.11 or newer is needed (found: $(python3 -V 2>/dev/null || echo 'no python3')). On Ubuntu 22.04: sudo apt install python3.11 python3.11-venv, then run this again."
# The system's own architecture, not the kernel's: 32-bit Raspberry Pi OS runs a 64-bit kernel on a
# Pi 4 or 5, so "uname -m" says aarch64 there while every program, Python included, is 32-bit.
arch=$(dpkg --print-architecture 2>/dev/null || uname -m)
case "$arch" in
  amd64|arm64|x86_64|aarch64) ;;
  armhf|armel|armv7l|armv6l)
    [[ $VOICE == 0 ]] || die "This is a 32-bit system ($arch), even if its kernel is 64-bit, and the local speech engines have no 32-bit builds. Install the 64-bit Raspberry Pi OS (Raspberry Pi Imager: \"Raspberry Pi OS Lite (64-bit)\"), or use --no-voice." ;;
  *) warn "Untested architecture $arch." ;;
esac
# A Raspberry Pi: say which, and whether its power supply or cooling is already letting it down.
model=$(tr -d '\0' 2>/dev/null </proc/device-tree/model || true)
if [[ $model == Raspberry* ]]; then
  say "Hardware: $model"
  throttled=$(vcgencmd get_throttled 2>/dev/null | sed -n 's/^throttled=//p' || true)
  if [[ $throttled == 0x* ]]; then
    if (( throttled & 0x10001 )); then
      warn "This Pi has had too little power since it started (under-voltage). That causes random crashes and can corrupt the SD card: use the official power supply."
    fi
    if (( throttled & 0xC000C )); then
      warn "This Pi has slowed itself down to cool off since it started. Give it a heatsink or fan (the Pi 5 Active Cooler, or a case with a fan)."
    fi
  fi
fi
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
[[ $VOICE == 0 ]] || (( mem_mb >= 1800 )) || warn "Only ${mem_mb} MB of RAM. Local speech recognition wants 2 GB or more; consider --no-voice."
need_mb=2500; [[ $VOICE == 0 ]] && need_mb=600
free_mb=$(df -Pm "$(dirname "$PREFIX")" | awk 'NR==2 {print $4}')
(( free_mb >= need_mb )) || die "Need about $need_mb MB free in $(dirname "$PREFIX"); only ${free_mb} MB available."
SYSTEMD=1
[[ -d /run/systemd/system ]] || { SYSTEMD=0; warn "systemd isn't running (container?): the service won't be installed or started."; }

# ------------------------------------------------------------------ system packages
PKGS=("$VENV_PKG" ca-certificates)
[[ $HOST == 1 ]] && PKGS+=(ffmpeg curl)  # curl: to wait for JARVIS to start, below
[[ $DEVICE == 1 ]] && PKGS+=(libportaudio2)
missing=()
for p in "${PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
if [[ $DESKTOP == 1 ]] && ! ls /usr/share/alsa/alsa.conf.d /etc/alsa/conf.d 2>/dev/null | grep -qiE 'pipewire|pulse'; then
  # PortAudio reaches the desktop's sound server (and so its Bluetooth speakers) through ALSA's
  # "default" device, which only points there with the sound server's ALSA plug-in.
  warn "ALSA doesn't seem to be routed to PipeWire or PulseAudio, so jarvis-device may not reach a"
  warn "Bluetooth speaker. Install pipewire-alsa (PipeWire) or libasound2-plugins (PulseAudio)."
fi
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

# ------------------------------------------------------------------ service
if [[ $SYSTEMD == 1 ]]; then
  say "Installing the systemd service"
  [[ $HOST == 1 ]] && run install -m 0644 "$SRC/deploy/systemd/jarvisd.service" /etc/systemd/system/jarvisd.service
  if [[ $DESKTOP == 1 ]]; then
    run install -d -m 0755 /etc/systemd/user
    run install -m 0644 "$SRC/deploy/systemd/user/jarvis-device.service" /etc/systemd/user/jarvis-device.service
    # A system-wide agent from an earlier --device install would compete for the microphone.
    if systemctl is-enabled --quiet jarvis-device 2>/dev/null; then
      say "Turning off the system-wide jarvis-device service: the desktop one replaces it"
      run systemctl disable --now jarvis-device
    fi
  elif [[ $DEVICE == 1 ]]; then
    run install -m 0644 "$SRC/deploy/systemd/jarvis-device.service" /etc/systemd/system/jarvis-device.service
  fi
  run systemctl daemon-reload
  if [[ $START == 1 ]]; then
    if [[ $HOST == 1 ]]; then
      if systemctl is-active --quiet jarvisd; then run systemctl restart jarvisd; else run systemctl enable --now jarvisd; fi
    fi
    if [[ $DEVICE == 1 && $DESKTOP == 0 ]]; then
      if systemctl is-active --quiet jarvis-device; then run systemctl restart jarvis-device; else run systemctl enable --now jarvis-device; fi
    fi
  fi
fi

desktop_steps() {
  [[ $DESKTOP == 1 ]] || return 0
  cat <<EOF

The microphone/speaker agent runs in your desktop session, so it can use a Bluetooth speaker:
  1. Connect the speaker (an Echo: say "Alexa, pair", then choose it in Bluetooth settings) and
     make it the sound output in Settings > Sound. Check the microphone (input) there too.
  2. As yourself, not with sudo, turn the agent on:
         systemctl --user enable --now jarvis-device
     Its log:                   journalctl --user -u jarvis-device -f
     Sound devices it can see:  /opt/jarvis/venv/bin/jarvis-device --list-devices
  3. Approve it in the Control Centre, on the Devices page.
EOF
}
[[ $DRY == 1 ]] && { desktop_steps; say "Dry run finished; nothing was changed."; exit 0; }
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
  desktop_steps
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
desktop_steps
