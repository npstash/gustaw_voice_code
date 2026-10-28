#!/usr/bin/env bash
# Install the systemd start units of both launchers (SRS.md, REQ-069 and REQ-070; DESIGN.md, section 9.2).
# Run this script by hand, as the account that runs Voice Code. It shows the units and asks before
# it installs them. It needs sudo. Record the change in nuc15_changes.md.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project="$(dirname "$here")"
user="$(id -un)"
group="$(id -gn)"

unit() {   # unit <part> <description>
    cat <<UNIT
[Unit]
Description=$2
Wants=network-online.target
After=network-online.target docker.service
Requires=docker.service

[Service]
Type=simple
User=$user
Group=$group
WorkingDirectory=$project/components/$1
ExecStart=$project/components/$1/run.sh
Restart=on-failure
RestartSec=10
TimeoutStopSec=60

[Install]
WantedBy=multi-user.target
UNIT
}

declare -A units=(
    [voice-code-server]="claude_code_server|Voice Code - Claude server (launcher)"
    [voice-code-client]="discord_voice_code|Voice Code - voice client (launcher)"
)
for name in "${!units[@]}"; do
    IFS="|" read -r part description <<<"${units[$name]}"
    echo "=== /etc/systemd/system/$name.service"
    unit "$part" "$description"
    echo
done
read -r -p "Install and enable these units? Type yes to continue: " answer
if [[ "$answer" != "yes" ]]; then
    echo "Nothing was installed."
    exit 0
fi
for name in "${!units[@]}"; do
    IFS="|" read -r part description <<<"${units[$name]}"
    unit "$part" "$description" | sudo tee "/etc/systemd/system/$name.service" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable voice-code-server.service voice-code-client.service
echo "Enabled. They start at the next boot. Start them now with:"
echo "  sudo systemctl start voice-code-server voice-code-client"
