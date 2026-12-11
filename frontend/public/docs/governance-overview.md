## Governance Overview

FERRY enforces institutional governance through capability-based access control, approval workflows, and a complete audit trail.

### Capability-Based Access

Every action in the platform requires a specific capability:

| Capability | Purpose |
|---|---|
| `project.manage` | Create and manage projects |
| `project.members.manage` | Add or remove project members |
| `project.resources.manage` | Attach or detach data resources |
| `bundle.create` | Create and edit Analysis Bundles |
| `bundle.submit` | Submit bundles for review |
| `bundle.review` | Approve, reject, or supersede bundles |
| `execution.run` | Request execution of approved bundles |
| `output.review` | Approve or reject output sets |
| `output.release` | Reserved; approval releases outputs automatically |
| `environment.manage` | Manage execution environments |
| `data.manage` | Manage data resources |
| `user.manage` | Manage user accounts |
| `terms.manage` | Publish and manage terms of service |
| `build.customize` | Use Custom Build strategy for bundles |

Your account's capabilities depend on your role. Researchers typically have
`bundle.create`, `bundle.submit`, and `execution.run`. Creating projects and
managing membership require `project.manage` and `project.members.manage`.

### Two-Stage Approval

All analyses pass through two independent approval stages:

1. **Bundle Approval** — A reviewer checks the analysis code before it can run.
2. **Output Approval** — A reviewer checks the results before they can be released.

This ensures no code executes and no data leaves without human oversight.

### Release Policy

Before an Output Set is released, FERRY runs deterministic checks on the exact
files that will leave the platform:

- every file is declared by the bundle;
- no executables, archives, or blocked file types;
- per-file and total size limits;
- tabular row and column limits;
- possible identifiers (email, phone, postcode, date);
- encoded blobs;
- size or file-count anomalies against the previous release.

A **block** prevents release; a **flag** is advisory and is shown to the
reviewer. The policy version is recorded with the release, and every non-pass
result is audited. The checks are heuristics: they complement, not replace,
human review.

### Terms of Service

The institution publishes:

- **Platform Terms** — governing overall platform access.
- **Dataset Terms** — governing use of specific data resources.

You must accept the latest version of each before use.

### Audit Trail

Every governance action generates an audit event. Events are:

- Immutable and append-only
- Attributable to the authenticated user
- Project-scoped for privacy
- Visible in the Audit Log

### Institutional Publications

The institution publishes:

- [Execution Environments](/environments) — approved runtimes
- [Data Resources](/resources) — curated datasets
- [Example Analyses](/examples) — educational analysis code
- [Bundle Templates](/templates) — downloadable starting points

These publications are authoritative and maintained by the institution.
