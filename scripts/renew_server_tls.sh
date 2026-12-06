#!/bin/sh
# Certbot deploy hook: renewal copies are visible through the directory bind mount.
set -eu

if [ "$#" -ne 3 ]; then
    echo 'Usage: renew_server_tls.sh PROJECT_ROOT TLS_DIRECTORY CERTIFICATE_NAME' >&2
    exit 2
fi
project_root=$1
tls_directory=$2
certificate_name=$3
case "$project_root:$tls_directory" in /*:/*) ;; *) echo 'Absolute paths required.' >&2; exit 2 ;; esac
case "$certificate_name" in ''|*[!a-z0-9.-]*) echo 'Invalid certificate name.' >&2; exit 2 ;; esac
[ "${RENEWED_LINEAGE:-}" = "/etc/letsencrypt/live/$certificate_name" ] || exit 0
[ -f "$project_root/.env.server" ] && [ -d "$tls_directory" ]

for name in fullchain.pem privkey.pem; do
    install -m 0640 -o root -g 101 "$RENEWED_LINEAGE/$name" "$tls_directory/$name"
done

# Frontend is identical in base/live profiles. Resolving only the base profile
# avoids exposing model secrets or recreating the live backend during renewal.
dc() {
    docker compose --project-name entropy-server \
        --env-file "$project_root/.env.server" \
        --file "$project_root/compose.server.yaml" "$@"
}
# docker exec -T still attaches stdin; never let it consume a surrounding script.
dc exec -T frontend nginx -t < /dev/null
dc exec -T frontend nginx -s reload < /dev/null
