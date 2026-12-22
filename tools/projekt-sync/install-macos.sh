#!/bin/bash
# Richtet den Projekt-Sync am Mac ein (launchd, alle 2 Minuten).
# Aufruf: bash install-macos.sh [SYNC_ORDNER]
set -eu
SYNC="${1:-$HOME/Projekte/T3}"
DIR="$HOME/.local/share/projekt-sync"
mkdir -p "$DIR" "$SYNC" "$HOME/Library/LaunchAgents"
cp "$(dirname "$0")/projekt_sync.py" "$DIR/"
PLIST="$HOME/Library/LaunchAgents/de.homelab.projekt-sync.plist"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>de.homelab.projekt-sync</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string><string>$DIR/projekt_sync.py</string><string>$SYNC</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>StartInterval</key><integer>120</integer>
  <key>RunAtLoad</key><true/>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Projekt-Sync eingerichtet: $SYNC (Log: $SYNC/.projekt-sync/log.txt)"
