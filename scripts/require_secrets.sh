#!/usr/bin/env bash
# For live.yml: whether a job has the secrets it needs. Each argument names an environment
# variable the step maps a secret to. When any is empty, a run started by hand or from a pull
# request skips the job with a notice that names the missing secrets (never a value), since Naib
# adds them by hand. The nightly schedule fails instead, so a lost secret can't turn the nightly
# run green by skipping everything.
#
#   scripts/require_secrets.sh "e2e-live" PDL_API_KEY ANTHROPIC_API_KEY
#
# Writes ready=true or ready=false to $GITHUB_OUTPUT for the steps that follow.
set -euo pipefail

job="$1"
shift
missing=()
for name in "$@"; do
  [[ -n "${!name:-}" ]] || missing+=("$name")
done

out="${GITHUB_OUTPUT:-/dev/stdout}"
if [[ ${#missing[@]} -eq 0 ]]; then
  echo "ready=true" >>"$out"
elif [[ "${GITHUB_EVENT_NAME:-}" == "schedule" ]]; then
  echo "::error title=$job can't run::The nightly run needs the ${missing[*]} Actions secret(s)."
  exit 1
else
  echo "::notice title=$job skipped::Add the ${missing[*]} Actions secret(s) to run $job."
  echo "ready=false" >>"$out"
fi
