#!/bin/sh
# azd postprovision hook: point the Easy Auth app registration at the web app.
set -eu

if [ -n "${AUTH_CLIENT_ID:-}" ] && [ -n "${WEB_FQDN:-}" ]; then
  az ad app update --id "$AUTH_CLIENT_ID" --web-redirect-uris "https://${WEB_FQDN}/.auth/login/aad/callback"
  echo "Sign-in redirect URI set for https://${WEB_FQDN}"
fi
