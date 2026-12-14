#!/usr/bin/env bash
# Runs the image's entrypoint against a fake mount table and a fake `node`, and
# asserts it warns when the data directory is not a mount: without one, every
# upload lives in the container's own layer and is lost when it is recreated.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
entrypoint="$(dirname "$(dirname "$here")")/scripts/docker-entrypoint.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

mkdir "$work/bin"
printf '#!/bin/sh\necho "node started"\n' > "$work/bin/node"
chmod +x "$work/bin/node"

# Real /proc/self/mountinfo lines: the fifth field is the mount point.
printf '%s\n' \
  '22 1 0:21 / / rw,relatime - overlay overlay rw' \
  '23 22 8:1 /var/lib/docker/volumes/gnomon-data/_data /data rw,relatime - ext4 /dev/sda1 rw' \
  > "$work/mounted"
printf '%s\n' '22 1 0:21 / / rw,relatime - overlay overlay rw' > "$work/unmounted"

printf '%s\n' \
  '22 1 0:21 / / rw,relatime - overlay overlay rw' \
  '23 22 8:1 /srv/my\040data /srv/my\040data rw,relatime - ext4 /dev/sda1 rw' \
  > "$work/spaced"

run() { # <mountinfo file> [DATA_DIR] -> combined output
  PATH="$work/bin:$PATH" TEAM_TOKEN=dummy DASHBOARD_KEY=dummy-dashboard DATA_DIR="${2:-/data}" GNOMON_MOUNTINFO="$1" \
    sh "$entrypoint" 2>&1 || true
}

fail=0
# A quiet start: no warning, AND the server started. Without the second half an
# entrypoint that aborted before printing anything would pass as "quiet".
quiet() { # <description> <output>
  if ! grep -q "WARNING" <<<"$2" && grep -q "node started" <<<"$2"; then
    echo "ok   - $1"
  else
    echo "FAIL - $1"
    printf '%s\n' "$2" | sed 's/^/       /'
    fail=1
  fi
}

check() { # <description> <output> <extended-regex> <expect: match|nomatch>
  if grep -Eq "$3" <<<"$2"; then found=match; else found=nomatch; fi
  if [ "$found" = "$4" ]; then
    echo "ok   - $1"
  else
    echo "FAIL - $1"
    printf '%s\n' "$2" | sed 's/^/       /'
    fail=1
  fi
}

out="$(run "$work/unmounted")"
check "warns when /data is not a mount" "$out" "WARNING: /data is not a mounted volume" match
check "still starts the server without a mount" "$out" "node started" match

out="$(run "$work/mounted")"
quiet "stays quiet when /data is a mount" "$out"
check "starts the server with a mount" "$out" "node started" match

out="$(run "$work/does-not-exist")"
quiet "stays quiet where there is no mount table to read" "$out"

out="$(run "$work/mounted" /data/gnomon)"
quiet "stays quiet when the data directory sits inside a mount" "$out"

out="$(run "$work/mounted" /data/)"
quiet "stays quiet with a trailing slash on the data directory" "$out"

out="$(run "$work/spaced" "/srv/my data")"
quiet "decodes escaped spaces in the mount table" "$out"

out="$(run "$work/mounted" /database)"
check "a sibling path with the same prefix is not inside the mount" "$out" "WARNING: /database" match

out="$(PATH="$work/bin:$PATH" TEAM_TOKEN=dummy GNOMON_MOUNTINFO="$work/unmounted" sh "$entrypoint" 2>&1 || true)"
check "defaults the data directory to /data" "$out" "WARNING: /data is not a mounted volume" match

out="$(PATH="$work/bin:$PATH" TEAM_TOKEN=dummy GNOMON_MOUNTINFO="$work/unmounted" sh "$entrypoint" 2>/dev/null || true)"
quiet "writes the warning to stderr, not stdout" "$out"

# A symlinked data directory counts where it points. pwd -P because the
# temporary directory itself may sit behind a symlink (/var on macOS).
real="$(cd "$work" && pwd -P)"
mkdir "$real/volume" "$real/plain"
ln -s "$real/volume" "$work/to-volume"
ln -s "$real/plain" "$work/to-plain"
printf '%s\n' \
  '22 1 0:21 / / rw,relatime - overlay overlay rw' \
  "23 22 8:1 /x $real/volume rw,relatime - ext4 /dev/sda1 rw" \
  > "$work/linked"
out="$(run "$work/linked" "$work/to-volume")"
quiet "follows a symlink into a mount" "$out"
out="$(run "$work/linked" "$work/to-plain")"
check "warns for a symlink to an unmounted directory" "$out" "WARNING" match

# Backslashes reach the comparison verbatim (awk -v would eat them).
mkdir "$real/back\\slash"
printf '%s\n' \
  '22 1 0:21 / / rw,relatime - overlay overlay rw' \
  "23 22 8:1 /x $real/back\\134slash rw,relatime - ext4 /dev/sda1 rw" \
  > "$work/backslash"
out="$(run "$work/backslash" "$real/back\\slash")"
quiet "decodes escaped backslashes and keeps them in the data path" "$out"

# The check is advisory: a failing readlink must not stop the server.
mkdir "$work/badbin"
printf '#!/bin/sh\nexit 1\n' > "$work/badbin/readlink"
chmod +x "$work/badbin/readlink"
out="$(PATH="$work/badbin:$work/bin:$PATH" TEAM_TOKEN=dummy DATA_DIR="$work/to-volume" \
  GNOMON_MOUNTINFO="$work/linked" sh "$entrypoint" 2>&1 || true)"
check "starts the server even when readlink fails" "$out" "node started" match

# DASHBOARD_KEY is optional at boot (uploads still work), but an unusable one
# keeps every browser out, so the operator must hear about it in the logs.
key_run() { # <DASHBOARD_KEY value> -> combined output
  PATH="$work/bin:$PATH" TEAM_TOKEN=dummy DASHBOARD_KEY="$1" GNOMON_MOUNTINFO="$work/mounted" \
    sh "$entrypoint" 2>&1 || true
}
# env -u: a DASHBOARD_KEY exported by the calling shell must not leak in.
out="$(env -u DASHBOARD_KEY PATH="$work/bin:$PATH" TEAM_TOKEN=dummy GNOMON_MOUNTINFO="$work/mounted" sh "$entrypoint" 2>&1 || true)"
check "warns when DASHBOARD_KEY is unset" "$out" "WARNING: DASHBOARD_KEY" match
check "still starts the server without DASHBOARD_KEY" "$out" "node started" match
out="$(key_run "")"
check "warns when DASHBOARD_KEY is empty" "$out" "WARNING: DASHBOARD_KEY" match
out="$(key_run dummy)"
check "warns when DASHBOARD_KEY equals TEAM_TOKEN" "$out" "WARNING: DASHBOARD_KEY" match
check "never prints the key's value" "$out" "=dummy|: dummy" nomatch
out="$(key_run another-secret)"
quiet "stays quiet with a distinct DASHBOARD_KEY" "$out"

# OIDC is opt-in. With it off TEAM_TOKEN stays required; with it fully set
# TEAM_TOKEN is optional; with only some of its variables set the container
# refuses to start, so a typo cannot quietly reopen the typed-email sign-in.
oidc_run() { # <env assignments...> -> combined output; nothing inherited from the caller
  env -u TEAM_TOKEN -u OIDC_ISSUER -u OIDC_CLIENT_ID -u OIDC_CLIENT_SECRET \
    -u OIDC_ALLOWED_DOMAINS -u PUBLIC_URL -u OIDC_ALLOW_TEAM_TOKEN \
    PATH="$work/bin:$PATH" DASHBOARD_KEY=dummy-dashboard GNOMON_MOUNTINFO="$work/mounted" "$@" \
    sh "$entrypoint" 2>&1 || true
}
full_oidc=(OIDC_ISSUER=https://idp.example.com OIDC_CLIENT_ID=client-1
  OIDC_CLIENT_SECRET=very-secret-value OIDC_ALLOWED_DOMAINS=example.com
  PUBLIC_URL=https://gnomon.example.com)

out="$(oidc_run)"
check "refuses to start without TEAM_TOKEN when OIDC is off" "$out" "FATAL: TEAM_TOKEN" match
check "does not start the server without TEAM_TOKEN when OIDC is off" "$out" "node started" nomatch

out="$(oidc_run "${full_oidc[@]}")"
quiet "starts without TEAM_TOKEN when OIDC is fully configured" "$out"

out="$(oidc_run TEAM_TOKEN=dummy "${full_oidc[@]}")"
quiet "starts with TEAM_TOKEN and OIDC both set" "$out"

# OIDC_ALLOW_TEAM_TOKEN keeps the token sign-in for people without an account,
# which needs a token to check: without one it only warns.
out="$(oidc_run OIDC_ALLOW_TEAM_TOKEN=1 "${full_oidc[@]}")"
check "warns when OIDC_ALLOW_TEAM_TOKEN is set without TEAM_TOKEN" "$out" "WARNING: OIDC_ALLOW_TEAM_TOKEN" match
check "still starts the server with OIDC_ALLOW_TEAM_TOKEN and no TEAM_TOKEN" "$out" "node started" match
out="$(oidc_run TEAM_TOKEN=dummy OIDC_ALLOW_TEAM_TOKEN=1 "${full_oidc[@]}")"
quiet "starts quietly with OIDC_ALLOW_TEAM_TOKEN and TEAM_TOKEN both set" "$out"

out="$(oidc_run TEAM_TOKEN=dummy OIDC_CLIENT_ID=client-1 OIDC_CLIENT_SECRET=very-secret-value)"
check "refuses to start with OIDC partially configured" "$out" "FATAL: OIDC is partially configured" match
check "names each missing OIDC variable" "$out" "missing: OIDC_ISSUER OIDC_ALLOWED_DOMAINS PUBLIC_URL" match
check "does not start the server with OIDC partially configured" "$out" "node started" nomatch
check "never prints an OIDC value" "$out" "very-secret-value|client-1" nomatch

out="$(oidc_run TEAM_TOKEN=dummy "${full_oidc[@]}" PUBLIC_URL=)"
check "an empty OIDC variable counts as missing" "$out" "missing: PUBLIC_URL" match

# The app trims every value, so a blank one is unset there too.
out="$(oidc_run TEAM_TOKEN=dummy "${full_oidc[@]}" "OIDC_ISSUER=   ")"
check "a blank OIDC variable counts as missing" "$out" "missing: OIDC_ISSUER" match
# The same shape rules as src/lib/oidc-config.ts, so a value the app would
# reject stops the container instead of booting with sign-in closed.
out="$(oidc_run "${full_oidc[@]}" "OIDC_ISSUER=https://idp example.com")"
check "refuses an issuer with a space inside, as the deploy does" "$out" "invalid: OIDC_ISSUER" match
out="$(oidc_run "${full_oidc[@]}" OIDC_ISSUER=accounts.example.com)"
check "refuses an issuer that is not an http(s) URL" "$out" "FATAL: OIDC is misconfigured — invalid: OIDC_ISSUER" match
check "does not start with a malformed issuer" "$out" "node started" nomatch
for bad in https://gnomon.example.com/base "https://gnomon.example.com/?x=1" gnomon.example.com "https://gnomon example.com"; do
  out="$(oidc_run "${full_oidc[@]}" PUBLIC_URL="$bad")"
  check "refuses PUBLIC_URL=$bad" "$out" "invalid: PUBLIC_URL" match
done
out="$(oidc_run "${full_oidc[@]}" PUBLIC_URL=https://gnomon.example.com/)"
quiet "accepts PUBLIC_URL with a trailing slash" "$out"
out="$(oidc_run "${full_oidc[@]}" "OIDC_ALLOWED_DOMAINS=*")"
quiet "accepts OIDC_ALLOWED_DOMAINS=*, which opens sign-in to any domain" "$out"
out="$(oidc_run "${full_oidc[@]}" "OIDC_ALLOWED_DOMAINS= , ,")"
check "refuses an allowlist with no domain" "$out" "invalid: OIDC_ALLOWED_DOMAINS" match

out="$(oidc_run OIDC_ISSUER=" " OIDC_CLIENT_ID=" " OIDC_CLIENT_SECRET=" " OIDC_ALLOWED_DOMAINS=" " PUBLIC_URL=" ")"
check "all-blank OIDC is off, so TEAM_TOKEN is required again" "$out" "FATAL: TEAM_TOKEN" match

# DEMO_MODE=1 is a public dashboard that takes uploads: it needs TEAM_TOKEN and
# a volume like any other, and a DEMO_DASHBOARD_KEY its /login shows filled in,
# so a visitor walks through a real sign-in. DASHBOARD_KEY plays no part there. Mirrors src/lib/demo.ts: the value is
# trimmed and must be exactly 1.
demo_run() { # <mountinfo file> <env assignments...> -> combined output; nothing inherited from the caller
  local mounts="$1"; shift
  env -u TEAM_TOKEN -u DASHBOARD_KEY -u DEMO_DASHBOARD_KEY -u DEMO_MODE -u OIDC_ISSUER -u OIDC_CLIENT_ID \
    -u OIDC_CLIENT_SECRET -u OIDC_ALLOWED_DOMAINS -u PUBLIC_URL \
    PATH="$work/bin:$PATH" GNOMON_MOUNTINFO="$mounts" "$@" \
    sh "$entrypoint" 2>&1 || true
}
out="$(demo_run "$work/mounted" DEMO_MODE=1 TEAM_TOKEN=dummy DEMO_DASHBOARD_KEY=demo-key)"
quiet "starts in demo mode with TEAM_TOKEN, DEMO_DASHBOARD_KEY and a volume" "$out"
check "says it is serving the demo" "$out" "Demo mode" match
out="$(demo_run "$work/mounted" "DEMO_MODE= 1 " TEAM_TOKEN=dummy DEMO_DASHBOARD_KEY=demo-key)"
check "trims DEMO_MODE, as the app does" "$out" "Demo mode" match
out="$(demo_run "$work/mounted" DEMO_MODE=1 DEMO_DASHBOARD_KEY=demo-key)"
check "still needs TEAM_TOKEN in demo mode, since it takes uploads" "$out" "FATAL: TEAM_TOKEN" match
out="$(demo_run "$work/mounted" DEMO_MODE=1 TEAM_TOKEN=dummy)"
check "refuses demo mode without DEMO_DASHBOARD_KEY, since its sign-in shows the key" "$out" "FATAL: DEMO_MODE=1 needs DEMO_DASHBOARD_KEY" match
out="$(demo_run "$work/mounted" DEMO_MODE=1 TEAM_TOKEN=dummy DASHBOARD_KEY=real-key)"
check "refuses demo mode with only DASHBOARD_KEY, which a demo never shows" "$out" "FATAL: DEMO_MODE=1 needs DEMO_DASHBOARD_KEY" match
out="$(demo_run "$work/mounted" DEMO_MODE=1 TEAM_TOKEN=dummy DEMO_DASHBOARD_KEY=dummy)"
check "refuses demo mode with DEMO_DASHBOARD_KEY equal to TEAM_TOKEN, which never opens the pages" "$out" "FATAL: DEMO_MODE=1 needs DEMO_DASHBOARD_KEY" match
out="$(demo_run "$work/mounted" DEMO_MODE=1 TEAM_TOKEN=dummy DEMO_DASHBOARD_KEY=demo-key)"
check "does not warn about DASHBOARD_KEY in demo mode, which ignores it" "$out" "WARNING: DASHBOARD_KEY" nomatch
out="$(demo_run "$work/unmounted" DEMO_MODE=1 TEAM_TOKEN=dummy DEMO_DASHBOARD_KEY=demo-key)"
check "still warns without a volume in demo mode, since uploads would be lost" "$out" "WARNING: /data is not a mounted volume" match
out="$(demo_run "$work/mounted" DEMO_MODE=true TEAM_TOKEN=dummy)"
check "any other DEMO_MODE value is not demo mode" "$out" "WARNING: DASHBOARD_KEY" match
out="$(demo_run "$work/mounted" DEMO_MODE=1 TEAM_TOKEN=dummy DEMO_DASHBOARD_KEY=demo-key OIDC_CLIENT_ID=client-1)"
check "still refuses a partial OIDC setup in demo mode" "$out" "FATAL: OIDC is partially configured" match
out="$(demo_run "$work/mounted" DEMO_MODE=1 TEAM_TOKEN=dummy DEMO_DASHBOARD_KEY=demo-key "${full_oidc[@]}")"
quiet "starts demo mode with OIDC too, so visitors can try the provider sign-in" "$out"
check "says it is serving the demo with OIDC" "$out" "Demo mode" match

exit "$fail"
