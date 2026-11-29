# Oxbridge Health Engineering Challenge: Prior Authorization API

Before a patient can have certain procedures, their doctor's office must ask the health plan for approval. This is called a **prior authorization**.

Imagine you've just joined our team. Our Utilization Management (UM) team needs a new prior authorization service, and you're building the backend API. Below is a note from your tech lead, followed by the UM team's requirements in their own words.

---

## Note from your tech lead

- **Stack:** Python and PostgreSQL. It should be runnable on AWS; you don't need to deploy it. Framework and libraries are your call.
- **AI tools:** Use AI coding tools; we do.
- **Identity:** our identity service issues each caller a token containing their user ID and role. Fake it however you like. You don't need sign-up or login.
- **Data:** seed data for members, providers, reviewers, coverage and patient–practice links is fine. You don't need screens or endpoints to manage it.
- We'll be living with this code for years, and the UM team changes its mind often. Write it the way you'd want to find it.
- These requirements came straight from the business. If something is unclear or seems to contradict something else, make a call and write it down, as you would on the job.

---

## Requirements from the Utilization Management team

### Who uses it
- **Members:** our patients.
- **Provider offices:** doctors' offices submitting requests for their patients.
- **Reviewers:** our nurses and physicians who decide requests.
- **Operations admins:** they keep the work moving.

Each of these groups has its own roadmap. Their needs change independently, often on different teams, and we'll be adding new groups (auditors are next).

### Submitting a request
- Offices submit requests for their patients, but only for patients linked to their practice.
- A request covers one or more procedures (CPT or HCPCS codes, each with a number of units), a diagnosis (ICD-10), and the planned date of service. Offices can attach a clinical note.
- We don't accept requests for procedures that have already happened; those go through retro review, which isn't part of this project. We also don't accept requests more than a year out.
- The patient must have active coverage on the date of service.
- Our provider offices are nationwide, from Maine to Hawaii.
- More than 30 units for a single procedure is almost always a typo.
- Offices complain constantly that when we reject a submission, they can't tell why. Tell them exactly what to fix.

### Reviewing a request
- Reviewers pick up new requests from the queue. Once a reviewer picks one up, it's theirs until they decide it or an admin hands it to someone else.
- Some of our physicians also see patients. A reviewer must never review a request for a patient they treat.
- Reviewers approve or deny each procedure individually, and any denial needs a reason. They submit their decision for the whole request at once.
- Decisions are final. Appeals are a separate process and not part of this project.

### Who sees what
- Members can see their requests and whether each procedure was approved. Clinical notes and reviewer reasoning are internal, and members must never see them.
- Offices see the requests they submitted.
- Admins see everything.

### Compliance
- We're audited regularly. For any request, we must be able to show every step: who did what, and when.
- Last year an audit found a request marked "approved" with no record of who approved it. That cannot happen again.
- We're a HIPAA-covered entity.

### Support
- When an office calls to say "my submission didn't go through," our support desk needs to find out what happened.

### Partners
- Several large provider groups will connect their own systems directly to this service. Their IT teams will build from our documentation alone.

### Wishlist (only if you have time)
- Offices would love to be notified when a decision is made.
- Team leads want to see how many open requests each reviewer has.

---

## What to submit

Create your own copy of this repo (**Use this template → Private**), build your solution there using synthetic data only, and add `rgavrilov5` as a collaborator when you're done.

Your README should include:
- **How to run it.** Step-by-step instructions to run it locally.
- **Decisions and assumptions.** In particular, anything in the requirements you found unclear or contradictory, and what you decided.
- **How you used AI.** What you asked it to do, where it got things wrong, and what you changed.

## What happens next

If your submission moves forward, we'll schedule a 45-minute session where you walk us through your code and make a small change to it live. Please be ready to explain any line in the repo.

---

## Implementation notes

### Current status

Phases 0–5 are complete:

- FastAPI application skeleton and PostgreSQL session setup
- Alembic migrations and the domain schema
- `GET /health`, `GET /ready`, `GET /v1/me`
- JSON logging, `X-Correlation-ID` middleware, and problem-detail errors
- Fake HMAC-signed identity tokens and a permission catalog
- Resource-level policies, including reviewer conflict-of-interest checks
- Request submission with all filing-time validation
- Structured rejection logs and persisted submission attempts
- Member and provider read endpoints with explicit redaction
- Reviewer queue with opaque cursor pagination, oldest first
- Claiming with row-level locking and one active assignment per request
- Per-procedure decisions, request-level `decided` attribution, and finality
- Admin assignment and reassignment with a required override reason
- Audit events for submissions, claims, assignments, reassignments, and decisions
- Queryable per-request audit trail and support lookup by request number or correlation ID
- Idempotent synthetic seed data for users, practices, members, coverage, and conflicts
- Docker Compose local stack
- GitHub Actions CI for lint, type checking, migrations, tests, and container build

Notifications and partner-facing idempotency remain out of scope for this iteration.

### Run with Docker

Prerequisite: Docker Desktop or another Docker engine with Compose.

```sh
docker compose up --build
```

The API is available at <http://localhost:8000>. Interactive docs are at
<http://localhost:8000/docs> and the OpenAPI document is at
<http://localhost:8000/openapi.json>.

PostgreSQL is exposed on host port `5433` to avoid conflicting with a local
PostgreSQL install. The application container connects to the database over the
Compose network. Migrations run automatically when the app container starts.

Seed the synthetic data once the database is up:

```sh
python -m app.seed
```

The seed is idempotent. It prints every seeded user, their ID, and a development
bearer token.

Check readiness:

```sh
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

Stop the stack:

```sh
docker compose down
```

### Run locally without Docker

Prerequisite: Python 3.12+ and a running PostgreSQL instance.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
# Edit DATABASE_URL if your PostgreSQL connection differs.

alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload
```

### Using the fake identity

In local environments, `POST /v1/dev/tokens` exchanges a seeded user ID for a
token. `GET /v1/dev/users` lists the seeded users.

```sh
curl -s http://localhost:8000/v1/dev/users

curl -s -X POST http://localhost:8000/v1/dev/tokens \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"<seeded-user-id>"}'

curl -s http://localhost:8000/v1/me \
  -H "Authorization: Bearer <access_token>"
```

The token is an opaque HMAC-signed payload containing the identity subject and
role. The user and role are loaded from the database on every request, so a
stale token cannot keep permissions the user no longer has. The development
endpoints return `404` when `ENVIRONMENT` is `production` or `staging`.

### Request API

| Method | Path | Who | Purpose |
|---|---|---|---|
| `POST` | `/v1/requests` | Provider | Submit a request for a linked member |
| `GET` | `/v1/me/requests` | Member | List the caller's own requests |
| `GET` | `/v1/me/requests/{id}` | Member | Own request detail, with internal fields redacted |
| `GET` | `/v1/practice/requests` | Provider | List the practice's requests |
| `GET` | `/v1/practice/requests/{id}` | Provider | Practice request detail |
| `GET` | `/v1/review/queue` | Reviewer | Unclaimed, non-conflicted requests oldest first |
| `POST` | `/v1/review/queue/{id}/claim` | Reviewer | Claim an open request |
| `GET` | `/v1/review/requests/{id}` | Reviewer, Admin | Actively assigned request with internal fields |
| `POST` | `/v1/review/requests/{id}/decisions` | Reviewer, Admin | Decide every procedure on a request |
| `GET` | `/v1/admin/requests` | Admin | List every request, newest first; filter by `request_number` |
| `GET` | `/v1/admin/requests/{id}` | Admin | Any request with internal fields |
| `GET` | `/v1/admin/requests/{id}/audit` | Admin | Chronological audit trail for a request |
| `GET` | `/v1/admin/submission-attempts` | Admin | Support lookup by correlation ID, request number, or outcome |
| `POST` | `/v1/admin/requests/{id}/assignment` | Admin | Assign or reassign an open request |

Example submission:

```sh
curl -s -X POST http://localhost:8000/v1/requests \
  -H "Authorization: Bearer <provider-token>" \
  -H 'Content-Type: application/json' \
  -d '{
    "member_id": "<seeded-member-id>",
    "diagnosis_code": "J45.909",
    "date_of_service": "2026-12-15",
    "procedures": [
      {"code_system": "cpt", "code": "99213", "units": 2}
    ],
    "clinical_note": "Persistent asthma, well controlled."
  }'
```

Filing rules enforced before anything is stored:

- The member must exist and be linked to the submitting provider's practice.
- The date of service cannot be in the past or more than 365 days in the
  future, evaluated in the practice's timezone.
- The member must have active coverage on the date of service.
- Each procedure must use a valid CPT or HCPCS code with 1–30 units.
- Procedure codes cannot repeat within one request.
- Diagnosis must be a plausible ICD-10 code.
- Clinical notes are optional, text-only, and capped at 20,000 characters.

All validation errors are returned together as problem-detail `errors`, each
with the exact field, a stable code, and a human-readable message. Requests that
pass API schema validation and reach the submission handler are recorded in
`submission_attempts`: accepted submissions and business-rule rejections. Each
record includes its outcome, correlation ID, actor, practice, member, date of
service, diagnosis, procedures, whether a clinical note was present, and any
filing errors. Requests rejected by schema validation before reaching the
handler are not recorded as submission attempts. Business-rule rejections are
also written to the structured log as `request_submission_rejected`. Clinical
note content is never stored in an attempt or written to logs.

### Review workflow

The queue returns requests with status `submitted` and no active assignment.
Requests for members in the reviewer's conflict list are omitted. Results are
ordered by `submitted_at` ascending with the request ID as a tiebreaker. Pass the
opaque `next_cursor` back as `cursor`; invalid cursors return a `422`
`invalid_cursor` problem detail.

```sh
curl -s 'http://localhost:8000/v1/review/queue?limit=20' \
  -H "Authorization: Bearer <reviewer-token>"

curl -s -X POST http://localhost:8000/v1/review/queue/<request-id>/claim \
  -H "Authorization: Bearer <reviewer-token>"
```

Claiming locks the request row, verifies the reviewer is not conflicted, and
creates the single active assignment. A second claim returns `409`
`request_not_claimable`. Reviewers can only read requests they are actively
assigned; admins can read any request.

Decisions cover every procedure on the request in one submission:

```sh
curl -s -X POST http://localhost:8000/v1/review/requests/<request-id>/decisions \
  -H "Authorization: Bearer <reviewer-token>" \
  -H 'Content-Type: application/json' \
  -d '{
    "decisions": [
      {"request_procedure_id": "<procedure-id>", "outcome": "approved"},
      {
        "request_procedure_id": "<other-procedure-id>",
        "outcome": "denied",
        "decision_reason": "Not covered by the plan.",
        "internal_note": "Benefit exclusion."
      }
    ]
  }'
```

A denial requires `decision_reason`, which is visible to members and providers.
`internal_note` is stored for reviewers and admins and never appears in member or
provider responses. The request status becomes `decided`; each procedure keeps
its own `approved` or `denied` outcome. The request records `decided_at` and
`decided_by_user_id`, and the active assignment is closed. A second decision
attempt returns `409 request_final`.

Admins can assign an unclaimed request or reassign one that is already in review:

```sh
curl -s -X POST http://localhost:8000/v1/admin/requests/<request-id>/assignment \
  -H "Authorization: Bearer <admin-token>" \
  -H 'Content-Type: application/json' \
  -d '{
    "reviewer_id": "<reviewer-id>",
    "override_reason": "Original reviewer is on leave."
  }'
```

`override_reason` is required when a request already has an active assignment.
Admins cannot assign a conflicted or inactive reviewer, and cannot change a
request after a final decision. Admins may also submit decisions directly; those
decisions are recorded in the audit trail with `admin_override: true` and close
any active reviewer assignment.

### Audit and support

Every workflow step is written to the append-only `audit_events` table. Admins
can retrieve a request's trail in chronological order:

```sh
curl -s http://localhost:8000/v1/admin/requests/<request-id>/audit \
  -H "Authorization: Bearer <admin-token>"
```

Each event includes the action, actor (ID, display name, and role), timestamp,
correlation ID, and structured details. Audit details never include clinical
note text or reviewer `internal_note` content.

Support can search submission attempts by the correlation ID returned to the
office or by request number:

```sh
curl -s 'http://localhost:8000/v1/admin/submission-attempts?correlation_id=<id>' \
  -H "Authorization: Bearer <admin-token>"

curl -s 'http://localhost:8000/v1/admin/submission-attempts?request_number=PA-2026-000123' \
  -H "Authorization: Bearer <admin-token>"

curl -s 'http://localhost:8000/v1/admin/requests?request_number=PA-2026-000123' \
  -H "Authorization: Bearer <admin-token>"
```

A rejected attempt contains the exact filing errors, so support can explain what
the office needs to fix without reading the clinical note. Accepted attempts link
to the created request.

### Roles and permissions

Permissions are capabilities, not role checks. New user groups, such as
auditors, can be added by granting existing permissions.

| Permission | Member | Provider | Reviewer | Admin |
|---|---:|---:|---:|---:|
| `me:read` | ✓ | ✓ | ✓ | ✓ |
| `requests:submit` | | ✓ | | ✓ |
| `requests:read:own` | ✓ | | | ✓ |
| `requests:read:practice` | | ✓ | | ✓ |
| `requests:read:assigned` | | | ✓ | ✓ |
| `requests:read:all` | | | | ✓ |
| `queue:read` | | | ✓ | ✓ |
| `requests:claim` | | | ✓ | ✓ |
| `requests:decide` | | | ✓ | ✓ |
| `requests:assign` | | | | ✓ |

Route guards enforce permissions. Separate resource policies answer questions
such as "is this the member's own request?", "does this provider belong to the
submitting practice?", and "is this reviewer conflicted?". Business invariants
are enforced separately in the workflow services added in later phases.

### Data model

- `users` — identity subject, email, role, optional practice.
- `practices` — name and IANA timezone used for business-date validation.
- `members` — demographics and optional member-portal user.
- `patient_practice_links` — which practices may submit for which members.
- `payers`, `plans`, `coverages` — dated insurance coverage per member.
- `reviewer_profiles` — nurse or physician reviewer details.
- `reviewer_patient_relationships` — absolute conflict-of-interest data.
- `prior_auth_requests` — request header, human-readable number, status, the
  coverage that was active on the date of service, and decision attribution.
- `requested_procedures` — CPT/HCPCS code and 1–30 units per procedure.
- `clinical_notes` — internal, text-only clinical note.
- `request_assignments` — reviewer ownership history, one active at a time.
- `procedure_decisions` — per-procedure outcome, reason, internal note, and
  deciding user.
- `audit_events` — append-only who/what/when trail with correlation ID.
- `submission_attempts` — accepted and rejected filing attempts for support
  lookup, including errors but never clinical note text.

### Checks

```sh
ruff check .
mypy app
pytest
```

The test suite uses SQLite for fast unit and policy tests. Migrations and
PostgreSQL-specific behavior are exercised in CI against PostgreSQL 16, and
`alembic check` can be used to detect model/migration drift.

### Configuration

Environment variables are read from `.env` or the process environment:

| Variable | Default | Purpose |
|---|---|---|
| `APP_NAME` | `prior-auth-api` | Service name |
| `APP_VERSION` | `0.1.0` | Service version |
| `ENVIRONMENT` | `local` | Deployment environment |
| `DATABASE_URL` | `postgresql+psycopg://prior_auth:prior_auth@localhost:5433/prior_auth` | PostgreSQL connection |
| `LOG_LEVEL` | `INFO` | Application log level |
| `AUTH_SECRET` | `dev-only-change-me` | Fake identity signing secret; replace outside local development |
| `AUTH_TOKEN_TTL_SECONDS` | `86400` | Token lifetime in seconds |

### Architecture

```text
HTTP client
   ↓
FastAPI              routes, validation, auth, problem-detail errors
   ↓
permissions/policies route capabilities and per-resource access
   ↓
SQLAlchemy           ORM, transactions, SQL generation
   ↓
psycopg              PostgreSQL driver
   ↓
PostgreSQL           storage
```

### Assumptions and decisions

- **Fake identity:** tokens are HMAC-signed subjects, not JWTs. The database is
  authoritative for role and active status.
- **Conflict of interest is absolute:** a reviewer with a treating relationship
  is blocked from claiming, assigning to, and deciding that member's request.
  Admins are subject to the same conflict check when they decide.
- **Roles vs. permissions:** routes check capabilities so future roles such as
  auditors do not require changes to every endpoint.
- **Enumerations:** stored as constrained strings rather than PostgreSQL enum
  types, so adding a value is a normal migration.
- **Timezones:** all persisted timestamps are timezone-aware UTC. The practice
  timezone is data used to interpret the date of service, not a storage concern.
- **Request numbers:** human-readable numbers are stored separately from the
  internal UUID and generated from a PostgreSQL sequence as `PA-{year}-{seq}`.
- **No retro review:** requests for past dates of service are rejected rather
  than routed elsewhere.
- **Submission window:** the 365-day limit is inclusive; a request exactly 365
  days out is accepted, 366 days is rejected.
- **Coverage snapshot:** the active coverage found at submission is recorded on
  the request so later coverage changes do not rewrite history.
- **Submission-attempt scope:** accepted submissions and business-rule
  rejections that reach the submission handler are persisted with their outcome,
  correlation ID, and filing errors. Business-rule rejections are also written
  to the structured log. Requests rejected by schema validation before the
  handler are not persisted as submission attempts. Clinical note text is never
  persisted in an attempt or logged.
- **Redaction:** member responses never include clinical notes. Provider
  responses include the note the office submitted. Reviewer internal notes are
  never serialized by member or provider endpoints.
- **Reviewer read scope:** a reviewer may read a request only while an active
  assignment exists. Admins can read every request and its audit trail.
- **Queue pagination:** the reviewer queue uses an opaque cursor over
  `(submitted_at, id)` instead of an offset so new submissions cannot shift a
  reviewer's place. Admin listing keeps offset pagination because it is an
  oversight view rather than a work queue.
- **One active assignment:** a request may have many historical assignments but
  at most one with `ended_at IS NULL`, enforced by a partial unique index and a
  row lock during claim and assignment.
- **Decision scope:** a decision submission must cover every procedure exactly
  once. This avoids partially decided requests.
- **Request status vs. procedure outcome:** the request has one terminal
  `decided` status, while each procedure carries its own `approved` or `denied`
  outcome. `decided_at` and `decided_by_user_id` make the decision attributable
  at the request level.
- **Finality:** `decided` is terminal in the MVP. Corrections or appeals would be
  new requests.
- **Admin override:** admins are operationally omnipotent but still subject to
  finality, conflict-of-interest, and reviewer-eligibility invariants. Their
  decisions and assignments carry `admin_override` or override-reason details in
  the audit trail.
- **Idempotency:** not implemented in the MVP. Retrying a decision or assignment
  can return a conflict; partner-facing idempotency keys are deferred to
  hardening.

### AI usage

I used AI as a coding and analysis assistant throughout the project. Before
making changes, I asked it to read this README and summarize the high-level
architecture, identify the application entry points, describe the API and
database layers, and map the domain models and their relationships. I explicitly
asked it not to modify files during this initial analysis.

I then worked through the implementation in phases: setting up the Python
project and technology stack; creating the application, domain, database, and
service layers; and wiring the request flow from authentication and
authorization through validation and services to PostgreSQL and the API
response. I also used AI to explore decisions around roles and permissions,
reviewer–patient relationships, coverage and plans, error handling, OpenAPI
documentation, auditing, pagination, and testing and command-line workflows.

AI initially missed important workflow rules: conflict-of-interest checks when
claiming a request, the intended scope of administrator actions, and the
finality of decisions (it allowed requests to be reopened). I caught and fixed
these by asking AI to write scenario-based tests, then using those scenarios to
check the behavior against the requirements.

