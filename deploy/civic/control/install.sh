#!/usr/bin/env bash
# Install the civic-control systemd service (run on the Pi).
set -euo pipefail
sudo cp "$HOME/civic/control/civic-control.service" /etc/systemd/system/civic-control.service
sudo systemctl daemon-reload
sudo systemctl enable --now civic-control
sleep 1
sudo systemctl --no-pager --lines=0 status civic-control | head -4
echo "civic-control -> http://$(hostname):8099/status"
