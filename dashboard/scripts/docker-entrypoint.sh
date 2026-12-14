#!/usr/bin/env sh
set -e

# Runs at container start, never at build: the image must build without any
# runtime secrets present, but must refuse to serve without a way to sign in.
#
# OIDC is opt-in: all of its variables, or none. Some but not all would leave
# the app with OIDC sign-in closed, so refuse to start and name what is
# missing (never the values). Mirrors src/lib/oidc-config.ts.
oidc_set=""
oidc_missing=""
for name in OIDC_ISSUER OIDC_CLIENT_ID OIDC_CLIENT_SECRET OIDC_ALLOWED_DOMAINS PUBLIC_URL; do
  value=""
  eval "value=\${$name:-}"
  # Blank counts as unset, as it does in the app, which trims every value.
  case "$value" in
    *[![:space:]]*) oidc_set=1 ;;
    *) oidc_missing="$oidc_missing $name" ;;
  esac
done
if [ -n "$oidc_set" ] && [ -n "$oidc_missing" ]; then
  echo "FATAL: OIDC is partially configured — missing:$oidc_missing (set all of them, or none; see .env.example)" >&2
  exit 1
fi

# All set: apply the app's shape rules too, so a value it would reject stops
# the container here instead of booting with sign-in closed.
trim() { printf '%s' "$1" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'; }
if [ -n "$oidc_set" ]; then
  oidc_invalid=""
  # In these globs `?` is "one more character": something after the scheme.
  # No whitespace inside either URL, as the deploy workflow's regexes require.
  issuer="$(trim "$OIDC_ISSUER")"
  case "$issuer" in
    *[[:space:]]*) oidc_invalid="$oidc_invalid OIDC_ISSUER" ;;
    http://?*|https://?*) ;;
    *) oidc_invalid="$oidc_invalid OIDC_ISSUER" ;;
  esac
  # PUBLIC_URL is an origin: scheme and host, at most a trailing slash.
  origin_url="$(trim "$PUBLIC_URL")"
  host="${origin_url#http://}"
  host="${host#https://}"
  case "$origin_url" in
    http://?*|https://?*)
      case "${host%/}" in
        ""|*/*|*\?*|*#*|*[[:space:]]*) oidc_invalid="$oidc_invalid PUBLIC_URL" ;;
      esac ;;
    *) oidc_invalid="$oidc_invalid PUBLIC_URL" ;;
  esac
  case "$OIDC_ALLOWED_DOMAINS" in
    *[!,[:space:]]*) ;;
    *) oidc_invalid="$oidc_invalid OIDC_ALLOWED_DOMAINS" ;;
  esac
  if [ -n "$oidc_invalid" ]; then
    echo "FATAL: OIDC is misconfigured — invalid:$oidc_invalid (see .env.example)" >&2
    exit 1
  fi
fi

# DEMO_MODE=1 is a public dashboard: every visitor reads the fictional team
# and their own uploads. Its /login shows DEMO_DASHBOARD_KEY filled in, so a
# visitor walks through a real sign-in, and DASHBOARD_KEY is never read; it still takes uploads, so TEAM_TOKEN and the
# volume matter as on any dashboard. Mirrors src/lib/demo.ts.
demo=""
if [ "$(trim "${DEMO_MODE:-}")" = "1" ]; then
  demo=1
  echo "Demo mode: a fictional team, plus each visitor's own uploads; the dashboard key and the team token are shown to everyone."
fi

# Without OIDC, TEAM_TOKEN is the only thing standing between the internet and
# uploads. With OIDC the provider proves who uploads, and TEAM_TOKEN is optional.
if [ -z "$oidc_set" ] && [ -z "${TEAM_TOKEN:-}" ]; then
  echo "FATAL: TEAM_TOKEN env var is required — set it in .env (see .env.example)" >&2
  exit 1
fi

# OIDC_ALLOW_TEAM_TOKEN keeps the token sign-in open, with OIDC on, for people
# without an account on the provider. It has nothing to check without a token,
# so the sign-in stays provider-only; warn rather than refuse.
if [ -n "$oidc_set" ] && [ "$(trim "${OIDC_ALLOW_TEAM_TOKEN:-}")" = "1" ] && [ -z "${TEAM_TOKEN:-}" ]; then
  echo "WARNING: OIDC_ALLOW_TEAM_TOKEN is set but TEAM_TOKEN is empty — people without an account on the provider cannot sign in; set TEAM_TOKEN to let them." >&2
fi

# Without a usable key the demo's sign-in has nothing to fill in, and nobody
# gets past /login without a provider account, so refuse to start. A key equal
# to TEAM_TOKEN counts as unusable, as in the app (dashboardKey in auth.ts).
# The demo has its own variable because its page shows the key to everyone: a
# real DASHBOARD_KEY left in the environment never ends up there.
if [ -n "$demo" ] && { [ -z "${DEMO_DASHBOARD_KEY:-}" ] || [ "${DEMO_DASHBOARD_KEY}" = "${TEAM_TOKEN:-}" ]; }; then
  echo "FATAL: DEMO_MODE=1 needs DEMO_DASHBOARD_KEY, set to something other than TEAM_TOKEN — the demo's sign-in page shows it filled in; DASHBOARD_KEY is not used in demo mode (see docs/teams/dashboard.md)" >&2
  exit 1
fi

# DASHBOARD_KEY opens the whole team's pages; with OIDC, so does signing in
# under an email in OIDC_MANAGER_EMAILS. Without a usable key the key form
# stays closed while uploads keep working, so this only warns; the value
# itself is never printed.
if [ -z "$demo" ] && { [ -z "${DASHBOARD_KEY:-}" ] || [ "${DASHBOARD_KEY}" = "${TEAM_TOKEN:-}" ]; }; then
  echo "WARNING: DASHBOARD_KEY is unset or equal to TEAM_TOKEN — the dashboard key sign-in stays closed until it is set to a different secret (see .env.example); only emails in OIDC_MANAGER_EMAILS, with OIDC on, can see the whole team. Uploads keep working." >&2
fi

# The image declares no VOLUME (Railway refuses to build one), so a container
# started without a mount on the data directory keeps every upload in its own
# layer and loses it when it is recreated. Warn rather than refuse: a throwaway
# trial run is a fair use. GNOMON_MOUNTINFO exists for the entrypoint test.
data_dir="${DATA_DIR:-/data}"
# A symlinked data directory counts where it points.
resolved="$data_dir"
if [ -e "$data_dir" ]; then resolved="$(readlink -f "$data_dir")" || resolved="$data_dir"; fi
mountinfo="${GNOMON_MOUNTINFO:-/proc/self/mountinfo}"
# Persisted when some mount other than / is the directory or one of its
# parents. Field 5 is the mount point, with spaces, tabs, newlines and
# backslashes escaped as octal. The path goes in through the environment
# because awk -v would read its backslashes as escapes.
on_a_mount() {
  GNOMON_DATA_PATH="$resolved" awk '
    BEGIN { d = ENVIRON["GNOMON_DATA_PATH"]; sub(/\/+$/, "", d) }
    {
      mp = $5
      gsub(/\\040/, " ", mp); gsub(/\\011/, "\t", mp); gsub(/\\012/, "\n", mp)
      gsub(/\\134/, "\\", mp)
    }
    mp != "/" && (d == mp || index(d, mp "/") == 1) { found = 1 }
    END { exit !found }
  ' "$mountinfo"
}
if [ -r "$mountinfo" ] && ! on_a_mount; then
  echo "WARNING: $data_dir is not a mounted volume — uploads will be lost when this container is recreated. Mount a volume or a host directory on $data_dir (see docs/teams/dashboard.md)." >&2
fi

exec node server.js
