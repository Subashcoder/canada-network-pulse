#!/usr/bin/env bash
# Bootstrap Terraform remote state (ADR-0006).
# Run once per subscription after: az login --tenant <tenant-id>
# Safe to re-run: every step is create-or-update.
set -euo pipefail
export MSYS_NO_PATHCONV=1   # stop Git Bash turning /subscriptions/... into a Windows path

# 0. variables (change the suffix)
RG=rg-cnp-tfstate
SA=stcnptfstate7k2q
LOC=canadacentral
ME=$(az ad signed-in-user show --query id -o tsv)

# 1. resource group, only for Terraform state
az group create --name $RG --location $LOC \
  --tags project=canada-network-pulse purpose=tfstate

#  if Microsoft.Storage resource provider isn't registered on your subscription
az provider register --namespace Microsoft.Storage

until [ "$(az provider show --namespace Microsoft.Storage --query registrationState -o tsv)" = "Registered" ]; do
  echo "waiting for Microsoft.Storage registration..."; sleep 10
done

# 2. storage account: no public blobs, TLS 1.2, locally redundant (cheapest)
az storage account create --name $SA --resource-group $RG --location $LOC \
  --sku Standard_LRS --kind StorageV2 \
  --min-tls-version TLS1_2 --allow-blob-public-access false \
  --tags project=canada-network-pulse purpose=tfstate

SA_ID=$(az storage account show --name $SA --resource-group $RG --query id -o tsv)

# 3. blob versioning: lets you recover an earlier state file
az storage account blob-service-properties update \
  --account-name $SA --resource-group $RG --enable-versioning true

export MSYS_NO_PATHCONV=1

# 4. give yourself data access, so you can sign in with Entra ID instead of storage keys

az role assignment create --assignee $ME \
  --role "Storage Blob Data Contributor" --scope $SA_ID

echo "waiting 60s for the role assignment to take effect..."; sleep 60

# 5. container for the state file, created with your Entra ID login
az storage container create --name tfstate --account-name $SA --auth-mode login