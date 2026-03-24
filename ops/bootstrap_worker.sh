#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y \
  build-essential \
  ca-certificates \
  curl \
  git \
  jq \
  libgl1 \
  python3.11 \
  python3.11-venv \
  python3-pip \
  xfsprogs

if ! command -v nvidia-smi >/dev/null 2>&1; then
  wget -qO /tmp/cuda-keyring.deb https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2204/x86_64/cuda-keyring_1.1-1_all.deb
  dpkg -i /tmp/cuda-keyring.deb
  apt-get update
  apt-get install -y cuda-toolkit-12-4 nvidia-driver-550
fi

if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  install -m 0755 /root/.local/bin/uv /usr/local/bin/uv
fi

id -u ltx >/dev/null 2>&1 || useradd --create-home --shell /bin/bash ltx

mkdir -p /opt/ltx-async-azure /opt/ComfyUI /mnt/ltx-models /etc/ltx-async-azure
chown -R ltx:ltx /opt/ltx-async-azure /opt/ComfyUI /mnt/ltx-models /etc/ltx-async-azure

if [[ -b /dev/disk/azure/scsi1/lun0 ]]; then
  if ! blkid /dev/disk/azure/scsi1/lun0 >/dev/null 2>&1; then
    mkfs.xfs -f /dev/disk/azure/scsi1/lun0
  fi

  if ! grep -q "/mnt/ltx-models" /etc/fstab; then
    echo "/dev/disk/azure/scsi1/lun0 /mnt/ltx-models xfs defaults,nofail 0 2" >> /etc/fstab
  fi
  mount -a
fi

if [[ ! -d /opt/ComfyUI/.git ]]; then
  sudo -u ltx git clone https://github.com/comfyanonymous/ComfyUI.git /opt/ComfyUI
fi

if [[ ! -d /opt/ComfyUI/custom_nodes/ComfyUI-LTXVideo/.git ]]; then
  sudo -u ltx mkdir -p /opt/ComfyUI/custom_nodes
  sudo -u ltx git clone https://github.com/Lightricks/ComfyUI-LTXVideo.git /opt/ComfyUI/custom_nodes/ComfyUI-LTXVideo
fi

cat >/etc/ltx-async-azure/worker.env <<'EOF'
TELEGRAM_BOT_TOKEN=replace-me
TELEGRAM_ALLOWED_CHAT_ID=123456789
TELEGRAM_WEBHOOK_SECRET=replace-me
AZURE_STORAGE_ACCOUNT_URL=
AZURE_SERVICE_BUS_NAMESPACE=
AZURE_SERVICE_BUS_QUEUE_NAME=ltx-jobs
AZURE_TABLE_NAME=jobstate
AZURE_JOBS_CONTAINER_NAME=jobs
AZURE_RESULTS_CONTAINER_NAME=results
AZURE_SUBSCRIPTION_ID=
AZURE_RESOURCE_GROUP_NAME=
AZURE_WORKER_VM_NAME=
WORKFLOW_TEMPLATE_PATH=/opt/ltx-async-azure/workflows/ltx-2.3-image-to-video.json
COMFYUI_API_URL=http://127.0.0.1:8188
COMFYUI_OUTPUT_DIR=/opt/ComfyUI/output
COMFYUI_INPUT_DIR=/opt/ComfyUI/input
WORKER_IDLE_TIMEOUT_SECONDS=600
SERVICE_BUS_MAX_WAIT_SECONDS=15
SERVICE_BUS_LOCK_RENEWAL_SECONDS=3600
EOF

echo "Base worker bootstrap complete. Copy this repo to /opt/ltx-async-azure and then run ops/deploy_worker_app.sh."
