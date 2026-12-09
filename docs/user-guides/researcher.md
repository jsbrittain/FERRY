# Researcher Guide

Task-oriented documentation for researchers using FERRY.

## Who is a Researcher?

A researcher creates projects, builds analysis bundles, submits analyses for review, and downloads released results. Researchers do not approve bundles, release outputs, or manage the platform.

## Capabilities

- **Projects**: create projects, view project details, browse project members
- **Analysis Bundles**: create, edit, upload files, configure execution environments
- **Submission checks**: submitting builds the environment and runs static checks
- **Submission**: submit bundles for institutional review
- **Execution**: request execution of approved bundles
- **Outputs**: download released output packages

## Projects

A **Project** is a permission boundary and collaboration space. Projects group related analyses and control which data resources they may access.

### Creating a project

1. From the homepage, click **Create Project**.
2. Enter a name and optional description.
3. Click **Create**.

You are automatically added as the first project member. The project appears in your project list immediately.

### Browsing projects

The Projects list shows projects relevant to you:
- Projects you created.
- Projects you were added to by another member.

### Project details

Inside a project, you will find:
- **Bundles tab** — analysis bundles associated with this project
- **Resources tab** — data resources attached to the project
- **Members tab** — people who can access this project
- **Execution Requests tab** — execution requests and their output sets

## Analysis Bundles

An **Analysis Bundle** describes what to run and how to run it. It captures: the analysis code, the execution environment, the data resources it needs, and how to invoke it.

### Creating a bundle

1. Inside your project, navigate to the **Bundles** tab.
2. Click **Create Bundle**.
3. Give the bundle a name, version, and optional description.
4. Select an **Execution Environment** from the institutional catalogue.
5. Choose a **Build Strategy** (Institutional Build is the default).
6. Click **Create**.

The bundle is created in **DRAFT** status. You can edit it freely.

### Uploading analysis code

1. Inside the bundle workspace, use the file manager to upload your analysis ZIP archive.
2. Alternatively, upload individual files.
3. Set the **entry point** (the script that starts your analysis).
4. Choose the **interpreter** (python, shell, or r).
5. Add any **CLI arguments** your script expects.

### Declaring dependencies

Dependencies are optional. Each execution environment provides a pinned set of
packages (shown under **Technical Reference** on the environment page). An
analysis that needs nothing beyond them needs no dependency file at all.

For extra packages, include one of:

- `requirements.txt` — Python packages, installed on top of the runtime's set.
- `environment.yml` — Conda packages, installed into the base environment.
- `images:` in `ferry.yml` — task container images for a Nextflow workflow.

Because bundles install on top of the runtime, a version you pin in your bundle
takes precedence over the runtime's pinned version.

Empty files are valid bundle content: they can be uploaded individually as well
as inside a ZIP.

#### Declaring container images for a Nextflow workflow

A Nextflow bundle must declare every container image its tasks use. The platform
preloads exactly those images, so an undeclared image fails instead of being
pulled at execution time:

```yaml
images:
  - ubuntu:24.04
  - amd64/debian:bookworm-slim
```

Each image is resolved to a platform independently: the host-native variant when
the image publishes one, otherwise the platform the host emulates. You do not
usually need to say anything about platforms. If an image must run under a
particular architecture — for example to match a pipeline that hard-codes one —
pin it per image:

```yaml
images:
  - ubuntu:24.04
  - amd64/debian:bookworm-slim

platforms:
  ubuntu:24.04: linux/amd64
```

A pin makes the platform part of the artefact a reviewer approves, and it is
recorded in the released `execution_metadata.json`. Pinning an image to a
platform the host cannot run fails the build with a message naming the setting
to change.

If your `nextflow.config` sets a platform itself (for example
`containerPlatform = 'linux/amd64'`), the build rejects the bundle whenever that
contradicts how an image will actually run — the pipeline would otherwise ask
the inner daemon for an image variant that was never preloaded, and the task
would fail during execution with an error that says nothing about the cause. The
message names both platforms. Either remove the directive or pin the image to
that platform under `platforms:`. A directive built from `${…}` cannot be
evaluated, so it is not checked; the build log notes when that happens.

### Declaring data resources

1. In the bundle workspace, open the **Resources** section.
2. Select the data resources your analysis needs from those attached to the project.
3. Your analysis will access them at `/data/{alias}`. For example, a resource with alias `demo-surveillance` is available at `/data/demo-surveillance/demo.csv`. The alias is displayed in the resource catalogue when you select it.

The same path is used in governed execution, and it works locally during development if you use the execution environment's base image. Representative datasets are published for you to develop against locally — the platform never runs them for you.

### Saving your work

The bundle workspace saves pending changes automatically before submitting. You can also save explicitly at any point.

## Submission

When you are ready for institutional review, **submit** your bundle.

### Submitting

1. Ensure the bundle is complete (entry point, files, execution environment, data resources declared).
2. Click **Submit for Review**.
3. If the bundle references data resources with active dataset terms, you will be prompted to accept them before submission proceeds.

After submission:
- The bundle transitions from **DRAFT** to **SUBMITTED** status.
- No further edits are permitted. The bundle is an immutable artefact.
- FERRY builds the execution environment and then runs static checks, automatically.
- Project members with `bundle.review` capability receive an email notification.

You cannot edit a submitted bundle. To make changes, create a new bundle version.

### Submission checks

Submitting builds your execution environment and then runs a **static check**. The
check does not run your analysis — it establishes that the bundle assembles:

- **Python** — the entry point compiles.
- **R** — the entry point parses.
- **Shell** — the script passes `bash -n`.
- **Nextflow** — the workflow parses (`nextflow inspect`), and every container image
  the pipeline resolves is declared in `ferry.yml`.

A reviewer cannot approve the bundle until the build is ready and the checks have
passed. The review queue shows *Awaiting build* or *Awaiting checks* until then.

If the build or the check fails, the bundle returns to **DRAFT** with the reason
attached and an email explaining what happened. This is not a rejection — nothing
was reviewed. Fix the problem and submit again.

Representative datasets are not used by the platform. They are published for you to
download and develop against locally.

## Execution

Once a bundle is approved (transitioned to **APPROVED_FOR_EXECUTION** by a moderator), you can request execution. If your analysis needs more scratch disk than the platform default, enter a requested quota when creating or editing the bundle; the moderator can approve or adjust it at review.

### Requesting execution

1. Find the approved bundle in your project.
2. Click **Request Execution**.
3. The execution request enters **PENDING** status.

The worker picks up the request and progresses through:
- **RUNNING** — container launched, analysis executing
- **COMPLETED** — analysis finished successfully
- **FAILED** — analysis encountered an error

During execution, your analysis runs in an isolated container with:
- No network access
- Read-only data mounts at `/data/{alias}`
- A writable output directory at `/output`
- A configurable timeout

You can view the execution log during and after execution.

## Outputs

After execution completes, an **Output Set** is created in **PENDING_REVIEW** status. You cannot access the outputs yet — they must pass institutional governance first.

### The approval pipeline

1. **PENDING_REVIEW** — Execution completed. Moderators inspect the outputs.
2. **RELEASED** — A moderator has approved the outputs. The Release Package ZIP has been created and is available for download.

### Downloading outputs

Once the output set reaches **RELEASED** status:

1. Navigate to the execution request in your project.
2. Click **Download**.
3. The Release Package ZIP contains:
   - All output files from the analysis
   - `execution_metadata.json` — execution metadata (request details, file listing)

The Release Package is the sole delivery mechanism for research results.

## See also

- [Quick Start](../getting-started/quick-start.md) — guided tutorial through the full workflow
- [Moderator Guide](moderator.md) — how bundles and outputs are reviewed
- [Architecture](../architecture-and-reference/architecture.md) — bundle lifecycle and governance model
