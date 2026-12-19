#!/usr/bin/env bash
set -uo pipefail
systemctl --user disable --now gearshiftd.service 2>/dev/null
rm -rf "$HOME/.local/share/gearshift" "$HOME/.local/bin/gearshift" "$HOME/.local/bin/gearshiftd" \
       "$HOME/.local/share/applications/gearshift.desktop" \
       "$HOME/.local/share/icons/hicolor/scalable/apps/gearshift.svg" \
       "$HOME/.config/systemd/user/gearshiftd.service"
systemctl --user daemon-reload
sudo rm -f /etc/udev/rules.d/70-gearshift.rules /etc/modules-load.d/gearshift.conf && sudo udevadm control --reload-rules
echo "Gearshift removed. Your profiles are still in ~/.config/gearshift (delete that folder to remove them too)."
