# nextflow-amd64

Small workflow-class fixture for foreign-architecture emulation.

It declares `amd64/debian:bookworm-slim`, a registry image with only a linux/amd64
variant, and runs `uname -m` inside the task. A successful execution proves the
Sysbox inner daemon received the QEMU binfmt handler and that the host opt-out
policy was not applied.
