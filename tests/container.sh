#!/usr/bin/env bash
set -euo pipefail
export GENFLOW_KEYS="$(openssl rand -hex 32)"
id=$(docker run --rm -d --read-only --cap-drop=ALL --security-opt=no-new-privileges --tmpfs /data:uid=10001,gid=10001 -p 127.0.0.1::8000 -e GENFLOW_KEYS "$1")
trap 'docker stop "$id" >/dev/null' EXIT
base=http://$(docker port "$id" 8000/tcp)
curl --retry 10 --retry-all-errors --retry-delay 1 -fsS "$base/readyz"
curl -fsS "$base/" | grep -q GenFlow
auth="Authorization: Bearer $GENFLOW_KEYS"
curl -fsS -H "$auth" -H 'Content-Type: text/plain' -d '1/2/26, 10:30 - A: Eclipse' "$base/api/chat"
curl -fsS -H "$auth" -H 'Content-Type: application/json' -d '{"question":"Eclipse"}' "$base/api/search" | grep -q Eclipse
