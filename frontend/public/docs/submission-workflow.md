## Submission Workflow

The submission workflow ensures every analysis is reviewed before execution and
every output is reviewed before release.

### Step 1 — Get a project

A project is created by a user with the project-management responsibility (a
maintainer or administrator), who adds you as a member. The project is your
team's collaborative workspace.

### Step 2 — Attach data resources

Attach the [Data Resources](/resources) you need for your analysis.

Dataset [Terms of Service](/terms) must be accepted before attaching.

### Step 3 — Create a draft bundle

Create a new Draft Bundle from the project's Analysis tab.

Configure:

- [Execution Environment](/environments)
- Entrypoint script
- Referenced Data Resources
- Build strategy

### Step 4 — Upload your code

Upload your Analysis Bundle ZIP. Include an `outputs.yml` declaration of the
files the analysis writes to `/output`; it is reviewed with the bundle. You can
also manage individual files within the workspace.

### Step 5 — Submit for review

Submitting builds the execution environment and runs static checks. Nothing is
executed against data. If either fails, the bundle returns to draft with the
reason so you can fix it and resubmit.

### Step 6 — Review

A reviewer may:

- **Approve** the bundle for execution.
- **Reject** the bundle with feedback.
- **Supersede** an approved bundle (replacing it with an updated version).

### Step 7 — Execution

The Worker runs your analysis in an isolated container with:

- No network access
- Read-only data mounts
- Resource limits (CPU, memory, PIDs)

### Step 8 — Output review and release policy

Execution outputs are collected into an Output Set. Before anything is
released, the [release policy](/docs/governance-overview#release-policy) checks
the exact files that will leave the platform. A **flag** is advisory; a
**block** refuses the release until the output is corrected. The report is
shown to the reviewer. If the bundle has no `outputs.yml`, the reviewer is told
the unexpected-file check could not run.

### Step 9 — Release and download

Approved outputs are released. You can download a release package containing
your results and execution metadata.

### Audit trail

Every governance action is recorded in the project's Audit tab for
institutional accountability.
