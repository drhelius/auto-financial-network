#!/bin/sh
# azd postdeploy hook: wait until the web app answers, then print the URLs.
set -eu

URL="https://${WEB_FQDN:?WEB_FQDN is not set}"
echo "Waiting for $URL/healthz ..."
i=0
until curl -fsS --max-time 10 "$URL/healthz" >/tmp/afn-health.json 2>/dev/null; do
  i=$((i + 1))
  if [ "$i" -ge 40 ]; then
    echo "WARNING: the web app did not answer within 10 minutes. Check the container app logs." >&2
    exit 0
  fi
  sleep 15
done
echo "Health: $(cat /tmp/afn-health.json)"
echo ""
echo "Control Center:     $URL/"
echo "Simulation Studio:  $URL/studio"
echo "First start generates the history in the background; the Studio shows its progress."
