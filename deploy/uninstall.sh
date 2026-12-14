#!/usr/bin/env bash
# Remove JARVIS OS installed by deploy/install.sh.
#
#   sudo deploy/uninstall.sh            # remove the service and software; KEEP /var/lib/jarvis
#   sudo deploy/uninstall.sh --purge    # also delete all data, settings, backups and the jarvis user
#
# Credentials you gave JARVIS (API keys, OAuth tokens) stay valid at their providers after
# this; revoke them there too if you won't use them again.
set -euo pipefail
PURGE=0
[[ ${1:-} == --purge ]] && PURGE=1
[[ $EUID == 0 ]] || { echo "Run with sudo." >&2; exit 1; }

if [[ -d /run/systemd/system ]]; then
  for unit in jarvis-device jarvisd; do
    systemctl disable --now "$unit" 2>/dev/null || true
    rm -f "/etc/systemd/system/$unit.service"
  done
  systemctl daemon-reload
fi
desktop_unit=/etc/systemd/user/jarvis-device.service
if [[ -e $desktop_unit ]]; then
  rm -f "$desktop_unit"
  echo "Removed the desktop jarvis-device service. If you turned it on, turn it off as yourself (no sudo):"
  echo "  systemctl --user disable --now jarvis-device"
fi
rm -rf /opt/jarvis
echo "Removed the JARVIS service and software."

if [[ $PURGE == 1 ]]; then
  echo "This deletes /var/lib/jarvis (settings, routines, encrypted credentials, backups),"
  echo "/var/lib/jarvis-device and /etc/jarvis. It can't be undone."
  read -r -p "Type 'delete' to continue: " answer
  if [[ $answer == delete ]]; then
    rm -rf /var/lib/jarvis /var/lib/jarvis-device /etc/jarvis
    userdel jarvis 2>/dev/null || true
    echo "All JARVIS data deleted."
  else
    echo "Kept your data."
  fi
else
  echo "Your data is still in /var/lib/jarvis. Reinstalling picks it up again."
fi
