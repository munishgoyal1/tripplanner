#!/usr/bin/env bash
# EMERGENCY: stop all Google Maps/Places spending now.
#
#   ./infra/gcp/google-kill-switch.sh             show what would be stopped (changes nothing)
#   ./infra/gcp/google-kill-switch.sh --stop      stop it (asks you to type STOP)
#
# For every project in infra/billing-guardrails.json, --stop does three things:
#   1. unlinks billing, so Google can no longer charge the project;
#   2. switches off every Maps and Places service;
#   3. deletes every API key (Google keeps deleted keys recoverable for 30 days).
# Projects themselves are not deleted. A failed step never stops the later ones.
# Google may still bill usage from before the stop.
#
# Options:
#   --yes                    skip the typed confirmation
#   --whole-billing-account  also unlink every other project on the same billing account
#   --config FILE            read projects from another guardrails file
#
# Works with the bash that ships with macOS. Needs gcloud and python3.
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
config="$here/../billing-guardrails.json"
stop=0; yes=0; whole=0
while [ $# -gt 0 ]; do
  case "$1" in
    --stop) stop=1 ;;
    --yes) yes=1 ;;
    --whole-billing-account) whole=1 ;;
    --config) shift; config="${1:?--config needs a file}" ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

# This project's sign-ins live in their own gcloud folder; use it when present.
if [ -z "${CLOUDSDK_CONFIG:-}" ] && [ -d "$HOME/.gcloud-tripplanner" ]; then
  export CLOUDSDK_CONFIG="$HOME/.gcloud-tripplanner"
fi
export CLOUDSDK_CORE_DISABLE_PROMPTS=1

command -v gcloud >/dev/null || { echo "gcloud is not installed or not on PATH." >&2; exit 2; }

read_config() {
  python3 -c '
import json, sys
gcp = json.load(open(sys.argv[1]))["gcp"]
print(gcp["operatorAccount"])
print(gcp["billingAccount"])
print(*[e["project"] for e in gcp["environments"]], gcp["opsProject"])
' "$config"
}
settings="$(read_config)" || { echo "Could not read $config" >&2; exit 2; }
account="$(printf '%s\n' "$settings" | sed -n 1p)"
billing="$(printf '%s\n' "$settings" | sed -n 2p)"
projects="$(printf '%s\n' "$settings" | sed -n 3p)"

g() { gcloud "$@" --account="$account"; }

# Any Maps Platform service, including ones the app never enabled itself.
maps_pattern='^(places|places-backend|maps-.*|maps[a-z]*|routes|routeoptimization|static-maps-backend|street-view-image-backend|streetviewpublish|directions-backend|distance-matrix-backend|elevation-backend|geocoding-backend|geolocation|timezone-backend|roads|tile|addressvalidation|aerialview|airquality|areainsights|mapmanagement|placewidgets|pollen|solar|weather)\.googleapis\.com$'

billing_on() { g billing projects describe "$1" --format='value(billingEnabled)'; }
keys() { g services api-keys list --project="$1" --format='value(name)'; }

echo "Google account: $account"
if [ "$whole" = 1 ]; then
  linked="$(g billing projects list --billing-account="$billing" --format='value(projectId)')" ||
    echo "  Could not list the projects on $billing; stopping the known ones only." >&2
  for project in $linked; do
    case " $projects " in *" $project "*) ;; *) extra="${extra:-} $project" ;; esac
  done
fi
extra="${extra:-}"

if [ "$stop" = 0 ]; then
  unread=0
  for project in $projects; do
    echo "$project"
    # Google leaves the field out when billing is off, so an empty answer means off.
    if value="$(billing_on "$project")"; then echo "  billing on: ${value:-False}"
    else echo "  billing on: COULD NOT READ"; unread=1; fi
    if value="$(g services list --enabled --project="$project" --format='value(config.name)')"; then
      echo "  Maps services on: $(printf '%s\n' "$value" | grep -E "$maps_pattern" | tr '\n' ' ')"
    else echo "  Maps services on: COULD NOT READ"; unread=1; fi
    if value="$(keys "$project")"; then echo "  API keys: $(printf '%s\n' "$value" | grep -c .)"
    else echo "  API keys: COULD NOT READ"; unread=1; fi
  done
  for project in $extra; do echo "$project (billing would be unlinked)"; done
  echo "Nothing was changed. Run again with --stop to stop everything above."
  exit "$unread"
fi

if [ "$yes" = 0 ]; then
  echo "This takes Google Maps and Places offline for: $projects$extra"
  printf 'Type STOP to continue: '
  read -r answer
  [ "$answer" = "STOP" ] || { echo "Cancelled. Nothing was changed."; exit 1; }
fi

failed=0
# Billing first, on every project: it is the step that ends new charges.
for project in $projects $extra; do
  if g billing projects unlink "$project" >/dev/null; then
    echo "$project: billing unlinked"
  else
    echo "$project: COULD NOT UNLINK BILLING" >&2; failed=1
  fi
done
for project in $projects; do
  if ! services="$(g services list --enabled --project="$project" --format='value(config.name)')"; then
    echo "$project: COULD NOT LIST SERVICES" >&2; failed=1; services=""
  fi
  for service in $(printf '%s\n' "$services" | grep -E "$maps_pattern"); do
    if g services disable "$service" --project="$project" --force >/dev/null; then
      echo "$project: $service off"
    else
      echo "$project: COULD NOT SWITCH OFF $service" >&2; failed=1
    fi
  done
  if ! names="$(keys "$project")"; then
    echo "$project: COULD NOT LIST API KEYS" >&2; failed=1; names=""
  fi
  for name in $names; do
    # Without the flag, Google can refuse to delete a key that was used recently.
    if g services api-keys delete "$name" --no-check-existing-usage >/dev/null; then
      echo "$project: key ${name##*/} deleted"
    else
      echo "$project: COULD NOT DELETE KEY ${name##*/}" >&2; failed=1
    fi
  done
done

for project in $projects $extra; do
  state="$(billing_on "$project")" || state="unknown"
  # Google leaves the field out when billing is off, so an empty answer means off.
  if [ -n "$state" ] && [ "$state" != "False" ]; then
    echo "$project: billing state is '$state', NOT confirmed off" >&2; failed=1
  fi
done
if [ "$failed" = 1 ]; then
  echo "NOT FULLY STOPPED. Close the billing account by hand:" >&2
  echo "  https://console.cloud.google.com/billing" >&2
  exit 1
fi
echo "Stopped. Billing is confirmed off on every project above."
