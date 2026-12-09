// Mixed-architecture fixture.
//
// Two processes, two images, one job:
//   - nativeTask uses ubuntu:24.04, which publishes an arm64 variant, so the
//     resolver should select the host-native platform;
//   - emulatedTask uses amd64/debian:bookworm-slim, which publishes only
//     linux/amd64, so on an arm64 guest the resolver must fall back to
//     emulation while nativeTask stays native.
//
// The per-image resolution is what distinguishes this from the two single-image
// fixtures: a platform decision made once for the whole pipeline would fail one
// of the two tasks.

nextflow.enable.dsl=2

process nativeTask {
    container 'ubuntu:24.04'
    publishDir '/output', mode: 'copy'
    output:
        path 'native.txt'
    script:
    """
    arch=\$(uname -m)
    test "\$arch" = "${params.expected_native_arch}"
    echo "\$arch" > native.txt
    """
}

process emulatedTask {
    container 'amd64/debian:bookworm-slim'
    publishDir '/output', mode: 'copy'
    output:
        path 'emulated.txt'
    script:
    """
    arch=\$(uname -m)
    test "\$arch" = "x86_64"
    echo "\$arch" > emulated.txt
    """
}

workflow {
    nativeTask()
    emulatedTask()
}
