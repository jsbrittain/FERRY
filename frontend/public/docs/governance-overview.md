## Governance Overview

FERRY protects sensitive data by reviewing both the analysis and its results
before anything leaves the institution. This page explains what that means for
your work.

### Two approval gates

1. **Analysis review** — before your bundle can run, a reviewer checks what it
   does and which data resources it declares.
2. **Output review** — before results are released to you, a reviewer checks
   the output set. Approval also releases it.

### Release policy

Every output set is checked automatically when execution finishes and again
immediately before release. The checks are deterministic and run whether or not
AI assistance is enabled.

| Check | What it looks for | Result |
|---|---|---|
| Declared outputs | files not listed in `outputs.yml`, or no declaration provided | Flag |
| File types | executables, binaries, undeclared archives | Block |
| Size | a file or the whole set above the platform limit | Block |
| Table shape | too many rows or columns | Flag |
| Identifiers | email addresses, phone numbers, postcodes, dates | Flag |
| Encoded content | long base64-like blocks | Flag |
| Anomaly | a set much larger than the previous release | Flag |

A **flag** is advisory: the release proceeds and the reviewer sees the reason.
A **block** refuses the release until the output is corrected.

The report, the policy version and the findings are stored with the output set
and shown to the reviewer under **Review → Outputs → Release policy**. A
non-pass result is recorded in the audit trail.

Opening a pending output set rechecks the policy against the current files and
the current policy version. The list marks a report from an older policy
version as needing recheck.

If the bundle does not include an `outputs.yml` declaration, the output set is
flagged and the reviewer is told the unexpected-file check could not run.

**What you can do**

- Declare outputs in `outputs.yml` at the bundle root.
- Prefer aggregated tables over row-level records.
- Avoid embedding identifiers in outputs.
- Do not produce executables or archives unless the institution has agreed.
- Keep output size consistent with earlier runs.

### Terms of service

The institution publishes:

- **Platform Terms** — governing overall platform access.
- **Dataset Terms** — governing use of specific data resources.

You must accept the latest version of each before use.

### Audit trail

Every governance action is recorded in the project's Audit tab. Events are
immutable, attributable to the authenticated user, and project-scoped for
privacy.

### Institutional publications

The institution publishes:

- [Execution Environments](/environments) — approved runtimes
- [Data Resources](/resources) — curated datasets
- [Example Analyses](/examples) — educational analysis code
- [Bundle Templates](/templates) — downloadable starting points

These publications are authoritative and maintained by the institution.
