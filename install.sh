#!/usr/bin/env bash
# Gearshift installer for any distro, including immutable ones (Bazzite, Silverblue, SteamOS-likes).
# Installs into your home folder; only the device-permission rule needs sudo.
set -euo pipefail
cd "$(dirname "$0")"

APP="$HOME/.local/share/gearshift"
BIN="$HOME/.local/bin"
say() { printf '\033[1;36m>>\033[0m %s\n' "$*"; }

command -v python3 >/dev/null || { echo "python3 is required"; exit 1; }
python3 - <<'PY' || { echo "Python 3.10 or newer is required"; exit 1; }
import sys; sys.exit(sys.version_info < (3, 10))
PY

# One installer for every distro. The Arch package installs the same files system-wide;
# having both means two copies, and whichever comes first in PATH wins.
if command -v pacman >/dev/null && pacman -Qq gearshift >/dev/null 2>&1; then
  echo "The Arch package of Gearshift is installed. Remove it first, then run this again:"
  echo "  sudo pacman -Rns gearshift"
  exit 1
fi

# A Python upgrade (e.g. 3.14 -> 3.15) leaves the old environment unable to import Gearshift:
# start that environment over (your settings in ~/.config/gearshift are untouched)
if [ -x "$APP/venv/bin/python" ] && ! "$APP/venv/bin/python" -c "import PySide6" >/dev/null 2>&1; then
  say "Python was upgraded since the last install: recreating the app environment"
  rm -rf "$APP/venv"
fi

if [ -d "$APP/venv" ]; then
  say "Updating Gearshift in $APP"
else
  say "Creating app environment in $APP (downloads PySide6, ~120 MB)"
fi
python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --quiet --upgrade pip
"$APP/venv/bin/pip" install --quiet .

mkdir -p "$BIN" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps" \
         "$HOME/.config/systemd/user"
ln -sf "$APP/venv/bin/gearshift"  "$BIN/gearshift"
ln -sf "$APP/venv/bin/gearshiftd" "$BIN/gearshiftd"
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/gearshift.svg"
cp gearshift/gui/gearshift.svg "$ICON"
# Absolute icon path: shows up even where the icon theme cache is stale (issue #2)
sed "s|^Exec=gearshift|Exec=$BIN/gearshift|; s|^Icon=.*|Icon=$ICON|" data/gearshift.desktop \
    > "$HOME/.local/share/applications/gearshift.desktop"
# Refresh menu and icon caches, so launchers pick up the icon without a re-login
touch "$HOME/.local/share/icons/hicolor"
if [ -f "$HOME/.local/share/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null; then
  gtk-update-icon-cache -q -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
fi
if command -v update-desktop-database >/dev/null; then
  update-desktop-database -q "$HOME/.local/share/applications" 2>/dev/null || true
fi
for k in kbuildsycoca6 kbuildsycoca5; do
  if command -v "$k" >/dev/null; then "$k" >/dev/null 2>&1 || true; break; fi
done
sed "s|^ExecStart=.*|ExecStart=$BIN/gearshiftd|; s|^WantedBy=.*|WantedBy=graphical-session.target default.target|" \
    data/gearshiftd.service > "$HOME/.config/systemd/user/gearshiftd.service"

say "Installing the device permission rule (needs sudo)"
sudo install -Dm644 data/70-gearshift.rules /etc/udev/rules.d/70-gearshift.rules
echo uinput | sudo tee /etc/modules-load.d/gearshift.conf >/dev/null
sudo modprobe uinput || true
sudo udevadm control --reload-rules
sudo udevadm trigger

say "Starting the Gearshift service"
systemctl --user daemon-reload
systemctl --user enable gearshiftd.service
systemctl --user restart gearshiftd.service   # an update must not leave the old version running

for other in solaar piper ratbagd openrgb; do
  if pgrep -x "$other" >/dev/null 2>&1; then
    say "Note: $other is running. Close it - two tools controlling the same device fight each other."
  fi
done
say "Done. Unplug and replug your receivers once, then open Gearshift from your app menu."
case ":$PATH:" in *":$BIN:"*) ;; *) say "Add $BIN to your PATH to run gearshift from a terminal.";; esac
