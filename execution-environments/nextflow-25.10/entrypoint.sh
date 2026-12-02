#!/bin/sh
#
# Start the inner Docker daemon, then run the command FERRY supplied.
#
# Task images are preloaded into this image at build time and the execution
# container has no network, so the daemon never pulls. `--iptables=false`
# avoids needing netfilter rules inside the (unprivileged) user namespace.
set -e

dockerd --iptables=false >/tmp/dockerd.log 2>&1 &

i=0
while [ "$i" -lt 60 ]; do
    docker info >/dev/null 2>&1 && break
    sleep 1
    i=$((i + 1))
done

if ! docker info >/dev/null 2>&1; then
    echo "ferry: inner docker daemon failed to start" >&2
    tail -n 20 /tmp/dockerd.log >&2 || true
    exit 1
fi

exec "$@"
