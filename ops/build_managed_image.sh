#!/usr/bin/env bash
set -euo pipefail

: "${RESOURCE_GROUP:?Set RESOURCE_GROUP}"
: "${LOCATION:=eastus}"
: "${ZONE:=1}"
: "${BUILD_VM_NAME:=ltx-image-builder}"
: "${BUILD_VM_SIZE:=Standard_NC24ads_A100_v4}"
: "${IMAGE_NAME:=ltx-gold-image}"
: "${ADMIN_USERNAME:=azureuser}"
: "${SSH_PUBLIC_KEY_FILE:?Set SSH_PUBLIC_KEY_FILE}"

az group create --name "${RESOURCE_GROUP}" --location "${LOCATION}" >/dev/null

az vm create \
  --resource-group "${RESOURCE_GROUP}" \
  --name "${BUILD_VM_NAME}" \
  --image Ubuntu2204 \
  --size "${BUILD_VM_SIZE}" \
  --zone "${ZONE}" \
  --admin-username "${ADMIN_USERNAME}" \
  --ssh-key-values @"${SSH_PUBLIC_KEY_FILE}" \
  --public-ip-sku Standard \
  --priority Regular >/dev/null

az vm run-command invoke \
  --resource-group "${RESOURCE_GROUP}" \
  --name "${BUILD_VM_NAME}" \
  --command-id RunShellScript \
  --scripts @"ops/bootstrap_worker.sh" >/dev/null

az vm deallocate --resource-group "${RESOURCE_GROUP}" --name "${BUILD_VM_NAME}" >/dev/null
az vm generalize --resource-group "${RESOURCE_GROUP}" --name "${BUILD_VM_NAME}" >/dev/null
az image create \
  --resource-group "${RESOURCE_GROUP}" \
  --name "${IMAGE_NAME}" \
  --source "${BUILD_VM_NAME}" >/dev/null

echo "Managed image created:"
az image show --resource-group "${RESOURCE_GROUP}" --name "${IMAGE_NAME}" --query id -o tsv
