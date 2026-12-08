#!/usr/bin/env bash
# For live.yml: whether a job has the secrets it needs. Each argument names an environment
# variable the step maps a secret to. When any is empty, the job is skipped with a notice that
# names the missing secrets (never a value) rather than failing, since Naib adds them by hand.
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
if [[ ${#missing[@]} -gt 0 ]]; then
  echo "::notice title=$job skipped::Add the ${missing[*]} Actions secret(s) to run $job."
  echo "ready=false" >>"$out"
else
  echo "ready=true" >>"$out"
fi
