# nextflow-mixed

Mixed native/emulated fixture for the workflow execution class.

One pipeline, two processes, two images, two different platform decisions:

| Process | Image | Variants published | Resolver should select |
|---|---|---|---|
| `nativeTask` | `ubuntu:24.04` | multi-arch | host-native platform |
| `emulatedTask` | `amd64/debian:bookworm-slim` | linux/amd64 only | `linux/amd64` (emulated on an arm64 guest) |

Each task asserts its own `uname -m` before writing it to `/output`, so a
successful execution proves both decisions were correct at runtime. The
acceptance spec additionally reads `execution_metadata.json` from the release
package and checks `image_platforms` and `emulated_platforms`, which proves the
*resolution policy* rather than only its outcome.

This is the case a single pipeline-wide platform setting cannot satisfy: pinning
`linux/amd64` for everything would deny `nativeTask` its native variant, and
preferring native for everything would fail `emulatedTask` outright. It is why
resolution is per image.

Uploaded as `interpreter: nextflow`, `entrypoint: main.nf`, against an execution
environment whose runtime is `nextflow-*`. The test builds the zip at run time
rather than checking one in.
