# API Overview

## Authentication

Authentication uses the **Local Identity Provider** with email/password login and
server-side sessions backed by PostgreSQL.

Sessions are maintained via HTTP-only secure cookies.

- `POST /api/auth/login` — authenticate with email and password
- `POST /api/auth/logout` — destroy the current session
- `GET /api/me` — get current user info and terms acceptance status

Session configuration (TTL, rate limiting) is managed through environment
variables documented in `.env.example`.

---

## Core Resources

### Users

- `POST /api/admin/users` — create a user (requires `user.manage`)
- `GET /api/admin/users` — list all users (requires `user.manage` or `user.read`)
- `GET /api/admin/users/{id}` — get user details (requires `user.manage` or `user.read`)

### Projects

- `POST /api/projects` — create a project
- `GET /api/projects` — list projects for the current user
- `GET /api/projects/{project_id}` — get project details

#### Project Members

- `GET /api/projects/{project_id}/members` — list members
- `POST /api/projects/{project_id}/members` — add a member
- `DELETE /api/projects/{project_id}/members/{user_id}` — remove a member

#### Project Resources

- `GET /api/projects/{project_id}/resources` — list allocated resources
- `POST /api/projects/{project_id}/resources` — allocate a resource
- `DELETE /api/projects/{project_id}/resources/{resource_id}` — deallocate

### Analysis Bundles

- `POST /api/projects/{project_id}/bundles` — create a bundle within a project (`requested_disk_mb` may request a larger runtime scratch quota)
- `POST /api/projects/{project_id}/bundles/upload` — upload and register a bundle ZIP archive
- `GET /api/projects/{project_id}/bundles` — list bundles in a project
- `GET /api/projects/{project_id}/bundles/{id}` — get bundle details (includes `ai_review` if AI assistance is configured)
- `PUT /api/projects/{project_id}/bundles/{id}` — update a bundle
- `POST /api/projects/{project_id}/bundles/{id}/ai-review` — trigger, retry, or refresh an AI analysis summary

### Execution Requests

- `POST /api/projects/{project_id}/execution-requests` — create an execution request within a project (snapshots the bundle's approved `disk_limit_mb`)
- `GET /api/projects/{project_id}/execution-requests` — list execution requests in a project
- `GET /api/projects/{project_id}/execution-requests/{id}` — get execution request details
- `GET /api/admin/execution-requests` — list all execution requests (admin)
- `GET /api/admin/execution-requests/{id}` — get execution request details (admin)
- `GET /api/admin/execution-requests/{id}/outputs` — get Output Set for an execution (admin)

### Output Sets

Outputs are governed as a collection (Output Set), not individually. The Output Set lifecycle is `PENDING_REVIEW → RELEASED`. Approval creates the ZIP Release Package, releases the outputs, and notifies the researcher.

- `GET /api/projects/{project_id}/execution-requests/{id}/outputs` — get the released Output Set (researcher-facing)
- `GET /api/projects/{project_id}/execution-requests/{id}/outputs/download` — download the Release Package ZIP (researcher-facing, only if RELEASED)
- `GET /api/admin/output-sets` — list all Output Sets (admin, all statuses)
- `GET /api/admin/output-sets/{id}` — get Output Set with member files (admin)
- `POST /api/admin/output-sets/{id}/approve` — approve and release (PENDING_REVIEW → RELEASED), creates ZIP
- `POST /api/admin/output-sets/{id}/reject` — reject (PENDING_REVIEW → REJECTED)
- `GET /api/admin/outputs/{id}` — inspect individual output artefact (admin)

### Terms of Service

Terms endpoints are unauthenticated (for reading current terms) or require `terms.manage` (for publishing).

- `GET /api/terms/platform/current` — get current platform terms
- `POST /api/terms/platform/accept` — accept the current platform terms
- `GET /api/terms/resources/{id}/current` — get current dataset terms for a resource
- `POST /api/terms/resources/{id}/accept` — accept dataset terms for a resource
- `GET /api/terms/status` — get acceptance status for all terms
- `GET /api/terms/check?resource_ids=...` — check acceptance status for specific resources

### Data Resources

- `GET /api/admin/resources` — list all data resources (admin)
- `GET /api/admin/resources/{id}` — get data resource details (admin)
- `POST /api/admin/resources/{id}/terms/publish` — publish dataset terms (requires `terms.manage`)

### Execution Environments

- `GET /api/execution-environments` — list available execution environments (researcher-facing, active only)
- `GET /api/admin/execution-environments` — list all execution environments (admin)
- `GET /api/admin/execution-environments/{id}` — get execution environment details (admin)

### Administration

- `POST /api/admin/terms/platform` — publish platform terms (requires `terms.manage`)
- `GET /api/admin/terms/status` — view terms management status (requires `terms.manage`)
- `POST /api/admin/bundles/{id}/approve` — approve a bundle for execution; optional `approved_disk_mb` sets the approved runtime quota (requires `bundle.review`)
- `POST /api/admin/bundles/{id}/reject` — reject a bundle (requires `bundle.review`)
- `POST /api/admin/bundles/{id}/supersede` — supersede a bundle (requires `bundle.review`)
- `GET /api/admin/bundles` — list all bundles (admin, tiered capability)
- `GET /api/admin/bundles/{id}` — get bundle details (admin, tiered capability)
- `POST /api/admin/output-sets/{id}/approve` — approve and release an output set (requires `output.review`)
- `POST /api/admin/output-sets/{id}/reject` — reject output set (requires `output.review`)
- `GET /api/admin/audit-events` — query the audit ledger (tiered capability)
  - Supports filters: `project_id`, `actor_id`, `resource_type`, `resource_id`, `event_type`, `date_from`, `date_to`
  - Supports pagination: `limit` (max 200), `offset`
  - Supports ordering: `order` (`asc`/`desc`, default `desc`)
  - Returns actor details (display name, email) via join to users table

### Projects Overview

- `GET /api/projects/overview` — every project the caller belongs to with the work queued in it (draft, awaiting approval, ready, running, awaiting review, released), in one request

### Health

- `GET /api/health` — platform operational status, including execution-store headroom (unauthenticated)

---

## Job Lifecycle

```
DRAFT
  │
  ↓ (submit) — builds the environment, then runs the static check
  │             failure → back to DRAFT (bundle.returned)
SUBMITTED
  ↓ (review/approve — only once build is ready and checks passed)
APPROVED_FOR_EXECUTION
  ↓
Execution Request → PENDING → RUNNING → COMPLETED / FAILED
                                    ↓
                            Output Set → PENDING_REVIEW → RELEASED
```

---

## Design Principles

- All endpoints are RESTful.
- Business logic lives in services, not controllers.
- API endpoints remain thin — they coordinate validation, authorisation, and service calls.
- Authorisation is capability-based, checked via `app.auth.policy`.
- All governance actions are recorded in the audit ledger.
