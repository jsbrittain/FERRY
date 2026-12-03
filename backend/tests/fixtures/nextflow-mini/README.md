# nextflow-mini

Fixture pipeline for the workflow-class end-to-end test.

Two processes, one `busybox` container spawn each, publishing to `/output`. It
exercises the whole path — bundle upload, `ferry.yml` ingestion, approval, build
with preloaded images, Sysbox execution, nested container spawning, output
harvest — without doing any analysis.

Uploaded as `interpreter: nextflow`, `entrypoint: main.nf`, against an execution
environment whose runtime is `nextflow-*`. The test builds a zip of this
directory at run time rather than checking one in.
