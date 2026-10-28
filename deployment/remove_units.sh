#!/usr/bin/env bash
# Stop and remove the systemd start units of both launchers (SRS.md, REQ-070).
# Run this script by hand. It needs sudo. Record the change in nuc15_changes.md.
set -euo pipefail
for name in voice-code-server voice-code-client; do
    sudo systemctl disable --now "$name.service" 2>/dev/null || true
    sudo rm -f "/etc/systemd/system/$name.service"
done
sudo systemctl daemon-reload
echo "The start units are removed."
