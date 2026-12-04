// Minimal amd64-only task used to prove binfmt registration inside Sysbox.

nextflow.enable.dsl=2

process architecture {
    container 'amd64/debian:bookworm-slim'
    publishDir '/output', mode: 'copy'
    output:
        path 'arch.txt'
    script:
    """
    uname -m > arch.txt
    """
}

workflow {
    architecture()
}
