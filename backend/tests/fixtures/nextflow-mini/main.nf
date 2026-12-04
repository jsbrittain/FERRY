// Minimal Nextflow pipeline used by the workflow-class end-to-end test.
//
// Two processes, one trivial container spawn each. It exists to prove the
// execution path (build, preload, nested container, output harvest), not to do
// any analysis.

nextflow.enable.dsl=2

process alpha {
    container 'ubuntu:24.04'
    publishDir '/output', mode: 'copy'
    output:
        path 'alpha.txt'
    script:
    """
    test "\$(uname -m)" = "${params.expected_arch}"
    echo "process alpha" > alpha.txt
    hostname >> alpha.txt
    id -u >> alpha.txt
    """
}

process beta {
    container 'ubuntu:24.04'
    publishDir '/output', mode: 'copy'
    output:
        path 'beta.txt'
    script:
    """
    echo "process beta" > beta.txt
    hostname >> beta.txt
    id -u >> beta.txt
    """
}

workflow {
    alpha()
    beta()
}
