# Maintainer Guide

Task-oriented documentation for maintainers using FERRY.

## Who is a Maintainer?

A maintainer has all moderator capabilities plus the authority to manage execution environments and manage data resources. Custom Build is available only with a separate grant and the platform setting enabled.

Maintainers bridge the gap between institutional governance and platform operations. They can perform every action in the research lifecycle except user management and terms management (which require administrator-level capabilities).

## Capabilities

All moderator capabilities, plus:
- **Approve output sets**: approval creates the Release Package and releases the outputs
- **Manage execution environments**: view and oversee the environment catalogue
- **Manage data resources**: view and oversee the resource catalogue
- **Custom Build**: available only when an administrator enables the platform setting and grants the `build.customize` capability

## Output release

Output release is part of output approval. When a moderator or maintainer approves an Output Set:

1. The platform creates a Release Package ZIP containing the output files and execution metadata.
2. The Output Set transitions to **RELEASED**.
3. The Release Package becomes available for researcher download.
4. The researcher receives an email notification that results are available.

Approval is the decision to distribute the results; there is no separate release action.

### Release considerations

- Approving an Output Set is an **irreversible** governance action. Only approve when you are certain the outputs are appropriate.
- The Release Package is the sole delivery mechanism for research results.
- Released output sets should be archived externally for compliance (see [Backup & Recovery](../administrator-guide/backup-and-recovery.md)).

## Runtime scratch and quotas

Executions run on a host-provisioned XFS scratch filesystem with a per-job project quota. The default quota is set by the platform; researchers may request more, and moderators approve or adjust it at bundle approval. The worker refuses to start work when scratch headroom is insufficient.

`ferry gc` reports/removes expired execution images and output working directories; use `make prune GC_ARGS=--dry-run` before a real prune.

## Custom Build

The **Custom Build** strategy allows a researcher to provide a custom `Dockerfile` that extends the institutional execution environment. This is useful when an analysis has specific system-level dependencies not covered by the curated environment.

Custom Build requires both the grant-only `build.customize` capability and the
global `custom_builds_enabled` platform setting. It is disabled by default and
must be enabled by an administrator. The capability can be granted to
individual trusted users through the user management UI.

When using Custom Build, the researcher provides a Dockerfile in the root of
the bundle archive. It must start `FROM ${BASE_IMAGE}` (the selected
environment) or a stage derived from it; `ADD` from a URL and arbitrary base
images are rejected. The platform uses this Dockerfile instead of the curated
institutional template when building the execution image.

## Viewing the audit log

Maintainers have access to the audit ledger. Use the **Audit Log** page to review all governance-significant events across the platform.

The audit log is read-only. It provides a permanent record of who did what and when.

## See also

- [Moderator Guide](moderator.md) — review and governance tasks
- [Researcher Guide](researcher.md) — bundle creation and submission
- [Administrator Guide](../administrator-guide/configuration.md) — platform management
