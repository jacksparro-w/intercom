# Sagittariuz Connect

**Enterprise Internal Communication & Collaboration Platform for Sagittariuz**

Sagittariuz Connect is a full-stack, self-hosted internal communication platform combining instant 1:1 and group messaging, structured department and announcement channels, ephemeral 24-hour employee stories, LiveKit WebRTC voice/video calls and meetings, polls, private S3-backed file sharing, personal encrypted-in-transit storage (**Pocket**), opt-in live location sharing, an employee directory, and an administrative governance console.

---

## 1. Architecture & Technology Stack

```mermaid
flowchart LR
    Browser["Next.js 16 App Router\nReact 19 · TypeScript · Tailwind v4"]
    API["FastAPI Backend\nREST + WebSockets (/ws)"]
    Worker["Background Worker\nExpiry & Meeting Reminders"]
    PG[("PostgreSQL 16\n41 Normalized Tables")]
    Redis[("Redis 7\nPresence · Streams · Rate Limits")]
    MinIO[("MinIO / S3 Private Buckets\nSigned URLs + Quarantine")]
    LiveKit["LiveKit WebRTC SFU\nAudio · Video · Screen Share"]

    Browser <-->|"HTTPS + X-CSRF-Token\nHttpOnly Session Cookie"| API
    Browser <-->|"Authenticated WebSocket\n+ Redis Stream Replay"| API
    Browser <-->|"Short-Lived Room JWT\nWebRTC Media"| LiveKit
    Browser -->|"Short-Lived Presigned GET"| MinIO
    API --> PG
    API --> Redis
    API --> MinIO
    API -->|"Mint Room Tokens"| LiveKit
    Worker --> PG
    Worker --> Redis
```

| Layer | Technologies |
|---|---|
| **Frontend** | Next.js 16 (App Router, `standalone` output), React 19, TypeScript (strict), Tailwind CSS v4 (`light-dark()` tokens), Radix/shadcn-style primitives, Lucide icons, Zustand, TanStack Query v5 |
| **Backend** | Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic migrations, Pydantic v2, Argon2id (`argon2-cffi`), PyOTP (TOTP MFA) |
| **Data & Real-Time** | PostgreSQL 16, Redis 7 (online presence sets, per-user event replay streams, sliding-window rate limiting), MinIO / S3-compatible private object storage (`boto3` v4 presigned URLs), LiveKit WebRTC SFU |
| **Quality Assurance** | Pytest + `pytest-asyncio` + `httpx` ASGI tests, Vitest + React Testing Library, Playwright multi-context Chromium E2E suite |

---

## 2. Core Modules & Capabilities

- **Authentication, Onboarding & MFA**: Company domain enforcement (`sagittariuz.com`, `sagittariuz.io`), admin-issued invitations, employee onboarding profile collection, approval workflow, optional TOTP MFA, device & session management, password reset, and instant session revocation on account deactivation.
- **Role-Based Access Control (RBAC)**: Five built-in organizational roles (`super_admin`, `hr_admin`, `department_admin`, `team_leader`, `employee`) backed by granular database permissions enforced on every API route and WebSocket subscription.
- **Three-Panel Responsive Workspace**: Collapsible `#111827` dark-navy navigation rail, filterable conversation list (`All`, `Unread`, `Pinned`, `Archived`), rich message thread panel, mobile bottom navigation, and full system/light/dark mode support using native `<dialog>` modals.
- **1:1 & Group Messaging**: Instant WebSocket delivery, Redis stream missed-event replay (`last_event_id`), typing indicators, online presence, sent/delivered/read receipts, replies, forwarding, editing, soft-deletion, emoji reactions, message pinning, starring, voice note recording, message reporting, user blocking, and retention-aware chat clearing.
- **Channels & Official Announcements**: Eight channel categories (`company_announcements`, `hr_announcements`, `engineering`, `marketing`, `sales`, `projects`, `general`, `events`), public & private channels, threaded comments, and publisher restrictions on company-wide announcement channels.
- **Employee Stories**: Text, image, and short video stories with 24-hour automatic expiry, colleague view tracking, emoji reactions, privacy scopes (`all_employees`, `department_only`, `team_only`), story muting, and pinned Company Updates.
- **Voice/Video Calling & Meetings (LiveKit)**: 1:1 audio/video calls, group calls, incoming call accept/decline banners, missed call tracking, scheduled & instant meetings, unique join codes, waiting room host admission, mute/remove host controls, screen sharing, in-meeting chat, and authorized recording notifications.
- **Polls & Voting**: Single-choice and multiple-choice polls inside groups and channels, optional anonymous voting, closing deadlines, and live vote distribution bars.
- **Files & Media Library**: Supports `PDF`, `DOCX`, `XLSX`, `PPTX`, `PNG`, `JPG`, `MP4`, `MP3`, and `ZIP` with extension, MIME, and magic-byte validation, malware inspection, quarantine bucket isolation, private bucket storage, and short-lived presigned download/preview URLs.
- **Pocket (Private Personal Space)**: Strict owner-only personal workspace for notes, links, saved messages, and private files organized with folders and tags.
- **Opt-In Live Location Sharing**: Explicit user-initiated current or time-bounded live location sharing inside conversations with one-click stop and automatic worker expiration.
- **Employee Directory, Global Search & Notifications**: Filterable directory with reporting hierarchy, permission-scoped global search across 7 entity groups, real-time notifications with deduplication, Do Not Disturb, and per-category preferences.
- **Admin & Compliance Console**: Platform KPIs, employee lifecycle & role assignment, department/team management, official announcement publishing, reported message moderation, audit log viewer, active session revocation, retention/legal-hold policies, and CSV report exports.

---

## 3. Quick Start

### Option A — Full Docker Compose Stack (Recommended)

```bash
cp .env.example .env
docker compose up --build -d
```

Services started:
- **Web App**: http://localhost:3000
- **FastAPI Backend & OpenAPI Docs**: http://localhost:8000/docs (Health: `/api/health`, Readiness: `/api/ready`)
- **LiveKit WebRTC Server**: `ws://localhost:7880`
- **MinIO Object Storage API / Console**: http://localhost:9000 / http://localhost:9001
- **PostgreSQL 16**: `localhost:5432`
- **Redis 7**: `localhost:6379`

### Option B — Local Hybrid Development

1. **Start infrastructure services**:
   ```bash
   cp .env.example .env
   docker compose up -d postgres redis minio livekit
   ```
2. **Backend & database migrations**:
   ```bash
   cd backend
   uv venv && uv pip install -e ".[dev]"
   .venv/bin/alembic upgrade head
   .venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```
   *(Optional background maintenance worker in another terminal)*:
   ```bash
   cd backend && .venv/bin/python -m app.workers.runner
   ```
3. **Frontend**:
   ```bash
   cd frontend
   pnpm install
   pnpm dev
   ```

### Option C — Cloud Deployment on Render (`render.yaml` Blueprint)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://dashboard.render.com/blueprint/new?repo=https://github.com/jacksparro-w/intercom)

[`render.yaml`](render.yaml) provisions and wires the complete multi-service production stack automatically:
1. **`sagittariuz-db`** — Managed PostgreSQL 16 (`postgres://` URLs are automatically normalized to `postgresql+asyncpg://`).
2. **`sagittariuz-redis`** — Managed Render Key Value (internal private network `ipAllowList: []`) for presence, replay streams, WebSocket tickets, and rate limiting.
3. **`sagittariuz-minio`** — Isolated Private Service (`pserv`) running S3-compatible MinIO storage on a persistent disk; files are served through short-lived HMAC-SHA256 signed `/api/files/stream` URLs so the bucket never needs public exposure.
4. **`sagittariuz-api`** — FastAPI REST + WebSocket (`wss://`) web service with Alembic startup migrations, auto-generated `SECRET_KEY` / `CSRF_SECRET`, and `/api/health` monitoring.
5. **`sagittariuz-worker`** — Background maintenance worker expiring 24-hour stories, live locations, polls, and sessions while dispatching meeting reminders.
6. **`sagittariuz-web`** — Next.js 16 standalone web service proxying `/api/*` over Render's private network (`BACKEND_HOSTPORT`) for first-party `HttpOnly` cookie security and auto-discovering `wss://` real-time sockets via `/api/auth/ws-ticket`.

> **WebRTC Audio/Video on Render**: Render services only route TCP/HTTP/WebSocket traffic (no raw UDP media port ranges). To enable live WebRTC audio/video calls and meetings on Render, create a free [LiveKit Cloud](https://cloud.livekit.io) project and paste `LIVEKIT_URL` (`https://<project>.livekit.cloud`), `LIVEKIT_WS_URL` (`wss://<project>.livekit.cloud`), `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` when prompted during Blueprint creation.

---

## 4. Seeded Development Accounts

On startup in non-production environments, idempotent seed data provisions departments (`EXEC`, `HR`, `ENG`, `PROD`, `GTM`), channels, a sample group and poll, a scheduled meeting (`SGZ-Q1-SYNC`), and the following accounts (all share password `Sagittariuz@2026!`):

| Email | Role | Status | Designation |
|---|---|---|---|
| `arjun.mehta@sagittariuz.com` | `super_admin` | `active` | Chief Executive Officer |
| `priya.nair@sagittariuz.com` | `hr_admin` | `active` | Head of People & Culture |
| `vikram.rao@sagittariuz.com` | `department_admin` | `active` | VP of Engineering |
| `ananya.sharma@sagittariuz.com` | `team_leader` | `active` | Principal Product Lead |
| `rohan.kapoor@sagittariuz.com` | `employee` | `active` | Senior Platform Engineer |
| `meera.iyer@sagittariuz.com` | `employee` | `active` | Product Designer |
| `kabir.das@sagittariuz.com` | `employee` | `deactivated` | Former Operations Analyst *(locked out)* |

---

## 5. Security Posture & Third-Party Dependency Disclosures

### Security & Privacy Controls
- **Passwords & Sessions**: Argon2id password hashing; opaque high-entropy session tokens stored SHA-256 hashed in PostgreSQL and delivered via `HttpOnly`, `SameSite=Lax` cookies (`sgz_session`), paired with HMAC double-submit CSRF protection (`sgz_csrf` cookie + `X-CSRF-Token` header).
- **Private Conversation & Pocket Isolation**: Global search, message endpoints, file downloads, and Pocket endpoints enforce strict membership/ownership checks. Administrators govern accounts, retention policies, audit logs, and user-submitted moderation reports **without** unrestricted read access to private employee DMs or Pocket items.
- **Transport Encryption vs. End-to-End Encryption (E2EE)**: Sagittariuz Connect **does not claim or advertise end-to-end encryption**. All traffic is designed for TLS/HTTPS and WSS in transit, while messages and metadata are persisted server-side in PostgreSQL and private S3 buckets to support enterprise retention policies, legal holds, multi-device history, and permission-scoped search. Implementing true E2EE across 1:1, group, attachment, and multi-device key-ratchet paths requires an independently audited Signal/MLS integration.

### External & Third-Party Service Dependencies
1. **Outbound Email / SMTP**: No external SMTP relay is bundled. In `APP_ENV=development`, registration and password-reset endpoints return `verification_token_dev` and `reset_token_dev` explicitly for local verification rather than simulating silent email delivery. Wire an enterprise SMTP/SES relay before production rollout.
2. **ClamAV Daemon (`clamd`)**: Uploaded files undergo strict extension, MIME, and magic-byte header validation plus TCP `INSTREAM` scanning against `CLAMAV_HOST:CLAMAV_PORT`. When no `clamd` daemon is reachable and `REQUIRE_CLAMAV_DAEMON=false`, the scanner runs built-in signature/executable checks and records `scan_engine="signature_guard"` on the file record. Set `REQUIRE_CLAMAV_DAEMON=true` alongside a live `clamd` container in production to fail closed.
3. **LiveKit TLS & TURN**: Local Docker Compose runs LiveKit on `ws://localhost:7880`. Production deployments across corporate firewalls require `wss://` TLS termination and a co-located TURN server.
4. **Web Push (VAPID)**: Real-time in-app and browser `Notification` alerts work out of the box over WebSockets; background Service Worker push delivery when tabs are closed requires provisioning `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY` in `.env`.

---

## 6. Operations: Monitoring, Backup & Recovery

- **Health & Readiness Probes**:
  - `GET /api/health` — Liveness check verifying database and Redis connectivity.
  - `GET /api/ready` — Readiness probe verifying PostgreSQL, Redis, and S3/MinIO bucket availability (`200 OK` or `503 Service Unavailable`).
  - `GET /api/metrics` — RBAC-protected (`platform:manage` or `audit:read`) Prometheus metrics exposition.
- **Automated Backup & Verified Restore**:
  ```bash
  # Create timestamped PostgreSQL custom dump + S3 bucket archive + SHA256SUMS
  ./scripts/backup.sh ./backups

  # Verify SHA-256 checksums and restore PostgreSQL + S3 objects
  ./scripts/restore.sh ./backups/<TIMESTAMP>
  ```

---

## 7. Running the Test Suites

```bash
# 1. Backend unit, API, RBAC, WebSocket, file-upload, and security tests (Phases 1–6)
cd backend
.venv/bin/pytest -v

# 2. Frontend strict TypeScript check + Vitest component tests (Phases 1–5)
cd ../frontend
pnpm typecheck
pnpm test

# 3. End-to-End Playwright multi-user browser suite (all 13 enterprise scenarios)
pnpm test:e2e
```
