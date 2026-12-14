#!/usr/bin/env bash
# Locks the security-relevant invariants of the deploy workflow. This does not
# prove the workflow deploys — it proves a future edit has not quietly removed
# host-key pinning, leaked a secret onto a command line, or made the deploy
# automatic.
set -uo pipefail

repo_root="$(cd "$(dirname "$0")/../../.." && pwd)"
wf="$repo_root/.github/workflows/dashboard-deploy.yml"

fail=0
check()  { if grep -Eq "$2" "$wf"; then echo "ok   - $1"; else echo "FAIL - $1"; fail=1; fi; }
refute() { if grep -Eq "$2" "$wf"; then echo "FAIL - $1"; fail=1; else echo "ok   - $1"; fi; }

if [ ! -f "$wf" ]; then
  echo "FAIL - $wf does not exist"
  exit 1
fi

check  "the deploy is manual"                     '^[[:space:]]+workflow_dispatch:'
refute "nothing deploys automatically"            '^[[:space:]]+(push|pull_request|schedule):'
check  "concurrent deploys are serialised"        '^[[:space:]]+group: dashboard-deploy'
check  "an in-flight deploy is never cancelled"   'cancel-in-progress: false'
refute "host-key checking is never disabled"      'StrictHostKeyChecking=no'
check  "host keys are pinned from a secret"       'DEPLOY_SSH_KNOWN_HOSTS'
check  "the image is referenced by the expected repo name"  'gnomon-dashboard:'
refute "the image is never pulled from a registry"          'docker pull|docker/login-action'
# load: true, never push: true — the image travels over SSH, and a registry push
# would put the team's image somewhere this deployment never authenticated to.
refute "the image is never pushed to a registry"            'push: true'
check  "the deploy refuses to overwrite a git checkout"     'gnomon/\.git'
check  "app.env is restricted on the host"        'chmod 600 app\.env'
check  "the image travels as a saved tarball"     'docker save'
check  "deploy.sh drives the host"                'deploy\.sh'
check  "key material is removed afterwards"       'rm -f ~/\.ssh/deploy_key'
refute "TRUST_PROXY is not enabled here"          'TRUST_PROXY'
check  "DASHBOARD_KEY reaches app.env"          'DASHBOARD_KEY: \$\{\{ secrets\.DASHBOARD_KEY \}\}'
check  "app.env carries DASHBOARD_KEY"           'for key in .*DASHBOARD_KEY'
for key in OIDC_ISSUER OIDC_CLIENT_ID OIDC_CLIENT_SECRET OIDC_ALLOWED_DOMAINS PUBLIC_URL OIDC_PROVIDER_NAME OIDC_MANAGER_EMAILS OIDC_ALLOW_TEAM_TOKEN; do
  check "$key reaches app.env"                   "$key: \\\$\\{\\{ secrets\\.$key \\}\\}"
done
# Secrets reach the box as a copied file. On an ssh command line they would be
# visible in `ps` to every other user on the VM and land in shell history.
# ssh/scp invocations wrap across backslash continuations, so a line-based
# grep would miss a secret spliced into the second or third line of one.
joined="$(sed -e :a -e '/\\$/N; s/\\\n//; ta' "$wf")"
refute_joined() { if grep -Eq "$2" <<<"$joined"; then echo "FAIL - $1"; fail=1; else echo "ok   - $1"; fi; }

refute_joined "no secret is interpolated into an ssh or scp invocation" '(ssh|scp) .*secrets\.'

# The app.env loop wraps across lines; match it whole, and from TEAM_TOKEN on,
# so the OIDC check loop above it cannot stand in for it.
check_joined() { if grep -Eq "$2" <<<"$joined"; then echo "ok   - $1"; else echo "FAIL - $1"; fail=1; fi; }
for key in OIDC_ISSUER OIDC_CLIENT_ID OIDC_CLIENT_SECRET OIDC_ALLOWED_DOMAINS PUBLIC_URL OIDC_PROVIDER_NAME OIDC_MANAGER_EMAILS OIDC_ALLOW_TEAM_TOKEN; do
  check_joined "app.env carries $key" "for key in TEAM_TOKEN [A-Z_ ]*$key"
done

# Behaviour, not text: run the "Render app.env" step's script as the runner
# would, with only the given secrets set, and look at what it decides.
render="$(awk '
  /- name: Render app.env/ { in_step = 1; next }
  in_step && /^ *run: \|/ { in_run = 1; match($0, /^ */); indent = RLENGTH + 2; next }
  in_run && /^ *- name:/ { exit }
  in_run { print substr($0, indent + 1) }
' "$wf")"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
printf '%s\n' "$render" > "$scratch/render.sh"
render_run() { # <env assignments...> -> "rc=<n> <error> | <app.env keys>"
  rm -f "$scratch/app.env"
  out="$(cd "$scratch" && env -i PATH="$PATH" "$@" bash -e render.sh 2>&1)"
  rc=$?
  keys="$( [ -f "$scratch/app.env" ] && cut -d= -f1 "$scratch/app.env" | tr '\n' ' ')"
  printf 'rc=%s %s | %s' "$rc" "$(grep -o '::error::[^.]*' <<<"$out" | head -1)" "$keys"
}
expect() { # <description> <output> <extended-regex>
  if grep -Eq "$3" <<<"$2"; then echo "ok   - $1"; else echo "FAIL - $1"; echo "       $2"; fail=1; fi
}
good=(OIDC_ISSUER=https://idp.example.com OIDC_CLIENT_ID=c OIDC_CLIENT_SECRET=s
  OIDC_ALLOWED_DOMAINS=example.com PUBLIC_URL=https://gnomon.example.com)
expect "renders a full OIDC set without TEAM_TOKEN" "$(render_run "${good[@]}")" '^rc=0 .*PUBLIC_URL'
expect "renders TEAM_TOKEN alone, as before OIDC"  "$(render_run TEAM_TOKEN=t)" '^rc=0  \| TEAM_TOKEN $'
expect "stops without TEAM_TOKEN or OIDC"          "$(render_run)" '^rc=1 ::error::TEAM_TOKEN'
expect "stops on a partial OIDC set"               "$(render_run OIDC_CLIENT_ID=c)" '^rc=1 ::error::OIDC is partially configured'
expect "a blank OIDC secret counts as unset"       "$(render_run "${good[@]}" "PUBLIC_URL=  ")" 'partially configured .*\| $'
for bad in "OIDC_ISSUER=idp.example.com" "PUBLIC_URL=https://gnomon.example.com/base" \
  "PUBLIC_URL=https://gnomon.example.com/?x=1" "PUBLIC_URL=https://gnomon example.com" "OIDC_ALLOWED_DOMAINS= , "; do
  expect "stops on $bad" "$(render_run "${good[@]}" "$bad")" "^rc=1 ::error::OIDC is misconfigured.*${bad%%=*}"
done
expect "accepts PUBLIC_URL with a trailing slash"  "$(render_run "${good[@]}" PUBLIC_URL=https://gnomon.example.com/)" '^rc=0'

exit "$fail"
