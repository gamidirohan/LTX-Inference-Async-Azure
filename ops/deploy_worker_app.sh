#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root." >&2
  exit 1
fi

APP_DIR="${APP_DIR:-/opt/ltx-async-azure}"
ENV_FILE="${ENV_FILE:-/etc/ltx-async-azure/worker.env}"

if [[ ! -f "${APP_DIR}/pyproject.toml" ]]; then
  echo "Expected the repo to exist at ${APP_DIR}" >&2
  exit 1
fi

pushd "${APP_DIR}" >/dev/null
uv venv .venv --python 3.11
uv sync --frozen || uv sync
popd >/dev/null

install -m 0644 "${APP_DIR}/ops/systemd/comfyui.service" /etc/systemd/system/comfyui.service
install -m 0644 "${APP_DIR}/ops/systemd/ltx-worker.service" /etc/systemd/system/ltx-worker.service

sed -i "s|__APP_DIR__|${APP_DIR}|g" /etc/systemd/system/comfyui.service /etc/systemd/system/ltx-worker.service
sed -i "s|__ENV_FILE__|${ENV_FILE}|g" /etc/systemd/system/comfyui.service /etc/systemd/system/ltx-worker.service

systemctl daemon-reload
systemctl enable comfyui.service ltx-worker.service
systemctl restart comfyui.service ltx-worker.service

echo "Worker application deployed and services restarted."
