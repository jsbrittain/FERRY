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

# Task images are built into this image as archives, one per image, because a
# multi-platform tag cannot be saved in a single archive when only one of its
# platforms was pulled. Load them into the quota-backed inner data root before
# the workflow starts.
if [ -f /opt/ferry/images.tar.gz ]; then
    echo "ferry: loading preloaded task images" >&2
    # The container rootfs is read-only; unpack into tmpfs.
    mkdir -p /tmp/ferry-images
    tar xzf /opt/ferry/images.tar.gz -C /tmp/ferry-images
    for img_tar in /tmp/ferry-images/*.tar; do
        [ -e "$img_tar" ] || continue
        docker load -i "$img_tar"
    done
    rm -rf /tmp/ferry-images
fi

# Foreign-architecture tasks need a binfmt handler inside this Sysbox
# container. Sysbox namespaces binfmt_misc, so host registrations are not
# visible here. A privileged nested container can mount and register the
# handler; the host QEMU files were bind-mounted by the executor.
if [ -n "${FERRY_EMULATION_PLATFORM:-}" ]; then
    # Some hosts (currently OrbStack) provide foreign-architecture execution
    # to the inner daemon without exposing handlers in the Sysbox binfmt
    # namespace. Probe first: if the host can run the foreign image, leave its
    # handler alone. On hosts without that support, register a private handler
    # through the trusted privileged helper.
    if docker run --rm --network none --platform "${FERRY_EMULATION_PLATFORM}" \
        --entrypoint /bin/true ferry/emulation-probe:local >/dev/null 2>&1; then
        echo "ferry: host already provides ${FERRY_EMULATION_PLATFORM} emulation" >&2
    else
        echo "ferry: registering ${FERRY_EMULATION_PLATFORM} emulation" >&2
        if ! docker image inspect ferry/qemu-helper:local >/dev/null 2>&1; then
            echo "ferry: QEMU helper image is missing from the execution image" >&2
            exit 1
        fi
        docker run --rm --privileged --network none \
            -e FERRY_QEMU_HANDLER="${FERRY_QEMU_HANDLER:-qemu-x86_64}" \
            -v /opt/ferry/emulation/qemu-x86_64-static:/usr/bin/qemu-x86_64-static:ro \
            -v /opt/ferry/emulation/qemu-binfmt:/usr/libexec/qemu-binfmt:ro \
            -v /opt/ferry/emulation/qemu.conf:/qemu.conf:ro \
            ferry/qemu-helper:local sh -c '
                set -e
                mkdir -p /proc/sys/fs/binfmt_misc
                mount -t binfmt_misc binfmt_misc /proc/sys/fs/binfmt_misc
                cat /qemu.conf > /proc/sys/fs/binfmt_misc/register
                test -e "/proc/sys/fs/binfmt_misc/${FERRY_QEMU_HANDLER}"
            ' || {
                echo "ferry: failed to register ${FERRY_EMULATION_PLATFORM} binfmt handler" >&2
                exit 1
            }
    fi
fi

exec "$@"
