#!/bin/sh
# azd preprovision hook: tool versions, resource providers, model quota, operators and the Easy Auth app registration.
set -eu

fail() { echo "ERROR: $*" >&2; exit 1; }

command -v az >/dev/null 2>&1 || fail "Azure CLI (az) is required: https://aka.ms/installazurecli"
az account show >/dev/null 2>&1 || fail "Run 'az login' first (the hooks use the Azure CLI)."
AZD_VERSION=$(azd version 2>/dev/null | sed -n 's/^azd version \([0-9.]*\).*/\1/p')
case "$AZD_VERSION" in
  1.3[9]* | 1.[4-9]* | [2-9]*) ;;
  *) fail "azd 1.39 or later is required (found '${AZD_VERSION:-unknown}')." ;;
esac

SUB="${AZURE_SUBSCRIPTION_ID:?AZURE_SUBSCRIPTION_ID is not set}"
LOC="${AZURE_LOCATION:-swedencentral}"
az account set --subscription "$SUB"

for ns in Microsoft.App Microsoft.Sql Microsoft.Network Microsoft.CognitiveServices Microsoft.ContainerRegistry \
  Microsoft.OperationalInsights Microsoft.Insights Microsoft.ManagedIdentity Microsoft.Storage; do
  if [ "$(az provider show --namespace "$ns" --query registrationState -o tsv 2>/dev/null)" != "Registered" ]; then
    echo "Registering resource provider $ns (can take a few minutes)..."
    az provider register --namespace "$ns" --wait
  fi
done

# Model quota (GlobalStandard tokens-per-minute, in thousands). Existing deployments of this environment count as used.
check_quota() {
  model="$1"; need="$2"
  q="[?name.value=='OpenAI.GlobalStandard.$model'] | [0]"
  used=$(az cognitiveservices usage list -l "$LOC" --query "$q.currentValue" -o tsv 2>/dev/null | cut -d. -f1 || true)
  limit=$(az cognitiveservices usage list -l "$LOC" --query "$q.limit" -o tsv 2>/dev/null | cut -d. -f1 || true)
  if [ -z "$used" ] || [ -z "$limit" ]; then
    echo "WARNING: could not read quota for $model in $LOC; continuing."
    return 0
  fi
  free=$((limit - used))
  if [ "$free" -lt "$need" ]; then
    echo "WARNING: $model GlobalStandard quota in $LOC: $free free, $need needed (fine if this environment already has it)."
  else
    echo "Quota OK: $model ($free free, $need needed)"
  fi
}
check_quota gpt-6.1-sol "${AFN_REASONING_CAPACITY:-200}"
check_quota gpt-6-luna "${AFN_VOLUME_CAPACITY:-300}"

UPN="$(az ad signed-in-user show --query userPrincipalName -o tsv 2>/dev/null || true)"
if [ -z "${AFN_OPERATORS:-}" ] && [ -n "$UPN" ]; then
  azd env set AFN_OPERATORS "$UPN" >/dev/null
  echo "Operators: $UPN (change with 'azd env set AFN_OPERATORS a@x.com,b@x.com')"
fi

if [ "${SKIP_EASY_AUTH:-false}" = "true" ]; then
  echo "SKIP_EASY_AUTH=true: the web app will NOT require sign-in."
  exit 0
fi
if [ -n "${AUTH_CLIENT_ID:-}" ] && az ad app show --id "$AUTH_CLIENT_ID" --query appId -o tsv >/dev/null 2>&1; then
  echo "Easy Auth app registration exists: $AUTH_CLIENT_ID"
  exit 0
fi
NAME="Autonomous Financial Network (${AZURE_ENV_NAME})"
echo "Creating Entra app registration '$NAME'..."
APP_ID=$(az ad app create --display-name "$NAME" --sign-in-audience AzureADMyOrg \
  --enable-id-token-issuance true --query appId -o tsv)
az ad app update --id "$APP_ID" --identifier-uris "api://$APP_ID"
az ad sp create --id "$APP_ID" >/dev/null 2>&1 || true
SECRET=$(az ad app credential reset --id "$APP_ID" --display-name easyauth --years 1 --query password -o tsv 2>/dev/null)
azd env set AUTH_CLIENT_ID "$APP_ID" >/dev/null
azd env set AUTH_CLIENT_SECRET "$SECRET" >/dev/null
echo "App registration created: $APP_ID"
