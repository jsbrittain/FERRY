// Minimal amd64-only task used to prove binfmt registration inside Sysbox.

nextflow.enable.dsl=2

process architecture {
    container 'amd64/debian:bookworm-slim'
    publishDir '/output', mode: 'copy'
    output:
        path 'arch.txt'
    script:
    """
    arch=\$(uname -m)
    test "\$arch" = "x86_64"
    echo "\$arch" > arch.txt
    """
}

workflow {
    architecture()
}
