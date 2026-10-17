#!/usr/bin/env bash
# GCE startup script for team dev VMs (runs as root on every boot; idempotent).
set -euo pipefail
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
apt-get update -y
apt-get install -y git python3
# every Google-login user on this VM (members of google-sudoers) may use docker without sudo
getent group google-sudoers >/dev/null && for u in $(getent group google-sudoers | cut -d: -f4 | tr ',' ' '); do
  usermod -aG docker "$u" || true
done
systemctl enable --now docker
