# ClipHeist — System Architecture

**Version:** 1.0 (working architecture baseline)  
**Prepared:** 9 December 2026  
**Status:** Draft — verify against source code and live infrastructure before operational use.

> This document describes the architecture as represented by the repository's README and product/feature/setup documentation. It intentionally omits account identifiers, host addresses, OAuth client IDs, and all secrets. It is a logical architecture, not a live infrastructure inventory.

## 1. Architecture at a glance

ClipHeist is composed of a public React/Vite website, a PeakCut-derived application UI served by a Python backend, media-processing workers/tools, external identity/payment/platform services, and persistent data stores.

```mermaid
flowchart TB
    U[User browser]
    FE[Public website\nReact + Vite]
    APP[Signed-in application UI\npeakcut-ui HTML/CSS/JS]
    API[Python application\nFastAPI]
    DB[(Application database\nSQLite or PostgreSQL)]
    SB[(Supabase\nAuth and account data)]
    POLAR[Polar checkout]
    WH[Website webhook endpoint]
    YT[Google OAuth / YouTube API]
    MEDIA[yt-dlp / FFmpeg / Pillow]
    ASR[Speech recognition\nlocal or remote worker]
    AI[Configured AI provider]
    STORE[(Media and runtime storage)]

    U --> FE
    U --> APP
    FE --> SB
    FE --> POLAR
    POLAR --> WH
    WH --> SB
    APP --> API
    API --> DB
    API --> SB
    API --> MEDIA
    MEDIA --> STORE
    API --> ASR
    API --> AI
    API <--> YT
    API --> STORE
    STORE --> APP
```

The diagram is intentionally logical. Exact call direction, token exchange, database ownership, and worker deployment must be confirmed from implementation/configuration.

## 2. Repository boundaries

| Path | Architectural responsibility |
|---|---|
| `frontend/` | Public React/Vite website. README identifies landing and pricing pages and a Vercel deployment. |
| `frontend/api/` or provider function paths | Public-site serverless endpoints, including the Polar webhook where configured. Verify actual file path in the current tree. |
| `peakcut-ui/` | Signed-in web application pages, documented as a single plain HTML/CSS/JavaScript interface served by the backend. |
| `backend/studio/server.py` | Main application server, HTTP routes, and request gate. |
| `backend/studio/config.py` | Central settings loaded from environment/configuration. |
| `backend/studio/auth.py` and `account.py` | Authentication/session and account-related operations. |
| `backend/studio/admin.py` | Administrative commands and functions. |
| `backend/studio/db.py` | Database schema/access layer; contributor notes describe SQLAlchemy Core and SQLite/PostgreSQL support. |
| `backend/studio/jobs.py` | Job orchestration, queueing, and video-processing pipeline. |
| `backend/studio/media.py` | Media retrieval/probing/audio preparation; yt-dlp is documented. |
| `backend/studio/transcribe.py`, `asr_worker.py` | Speech-to-text orchestration and worker execution. |
| `backend/studio/brain.py` | Prompt definitions and AI-assisted candidate/copy decisions. |
| `backend/studio/ai.py` | AI-provider integration and AI configuration. |
| `backend/studio/render.py` | Clip cutting, layouts, captions, and output rendering via FFmpeg/Pillow. |
| `backend/studio/live.py` | Live-stream recording and clipping. |
| `backend/studio/usage.py` | AI usage/token accounting for the dashboard. |
| `backend/tests/` | Backend tests; repository documentation provides `python tests/run.py`. |
| `backend/deploy/` | Deployment scripts and service configuration. |
| `backend/data/` | Runtime data, local videos/clips/database/model files; documented as git-ignored. |
| `docs/` | Product, setup, deployment, contributor, feature, and API/provider documentation. |

## 3. Main runtime components

### 3.1 Public website

The Vite/React application serves product discovery and plan selection. The repository documentation identifies a landing route and a pricing route. It integrates with the configured Supabase identity/account layer and opens Polar checkout for purchases. The public application is deployed independently from the clipping backend.

### 3.2 Signed-in application

The backend serves the PeakCut-derived interface from `peakcut-ui/`. The interface uses ordinary HTML, CSS, and JavaScript rather than a separate React build. It provides the operational views described in the feature notes: home, videos/jobs, clip editor, channels/creator workspaces, settings, accounts/admin, and posting queue. Some upstream screens or integration cards are intentionally hidden in the ClipHeist product configuration.

### 3.3 Application API and user context

`studio.server` handles HTTP routes and applies a request gate for identity, limits, and headers. The contributor notes specify that request identity must come from session context (`ctx.uid()`), not from user-controlled request-body fields. Background tasks must explicitly establish user context when running. User-visible state mutations must update the per-user synchronization counter through the documented mechanism (`ctx.bump()`), which is consumed by the UI's `/api/sync` polling.

### 3.4 Job processing

The processing path is asynchronous. At a logical level it consists of:

1. Validate the URL/upload and user allowance.
2. Create a job record and queue the work.
3. Acquire source media or the required audio/video segments.
4. Probe and prepare media.
5. Obtain transcript/timing and other candidate signals.
6. Ask the configured AI layer to rank candidate moments and create clip metadata.
7. Render selected clips and cover images.
8. Persist output metadata and make files available to the owner.
9. Update job/clip state and notify the UI through the sync mechanism.

Implementation details such as queue persistence, worker concurrency, and retry counts must be confirmed from source and environment settings.

### 3.5 Media and AI components

- **yt-dlp:** source retrieval for supported streaming/video sites.
- **FFmpeg:** media probing, audio/video extraction, cutting, scaling, composition, and encoding.
- **Pillow:** image/caption-related rendering support.
- **ASR:** the project documentation identifies Parakeet/sherpa-onnx and remote speech workers. Exact runtime path is configurable and must be verified per deployment.
- **AI provider layer:** `ai.py` abstracts external AI calls; `brain.py` contains prompts and text handling. The provider named in older product documents may not match the provider currently configured in production.

### 3.6 Identity, payment, and publishing integrations

- **Supabase:** documented for user/profile, plan, credit, order, and waitlist information; also used for website authentication.
- **Google OAuth:** used for user sign-in and delegated YouTube access. Keep sign-in scopes and YouTube upload scopes distinct and minimal.
- **Polar:** checkout and payment event provider. A website webhook validates the provider signature, records the order, and updates entitlements through the account data layer.
- **YouTube Data API:** connected-account posting and queue functionality. Instagram and TikTok integrations are documented as hidden/deferred and are not part of the current baseline.

## 4. Key data flows

### 4.1 Sign-in and account bootstrap

```mermaid
sequenceDiagram
    actor User
    participant Web as Public React site
    participant Google as Google OAuth
    participant SB as Supabase Auth / data
    participant App as ClipHeist app

    User->>Web: Choose Google sign-in
    Web->>Google: OAuth identity flow
    Google-->>Web: Identity result / token
    Web->>SB: Authenticate and establish account
    SB-->>Web: Authenticated user context
    Web-->>User: Show signed-in state
    User->>App: Open clipping application
    App->>SB: Resolve/validate account context (implementation-specific)
    SB-->>App: Account/entitlement data
```

**Verification needed:** the precise token/session handoff between the React website, Supabase, and the PeakCut-derived backend. Do not assume the diagram is a complete protocol specification.

### 4.2 Payment and entitlement

```mermaid
sequenceDiagram
    actor User
    participant Web as Public website
    participant Polar
    participant Hook as Server-side webhook
    participant SB as Supabase data
    participant App as ClipHeist app

    User->>Web: Select current plan
    Web->>Polar: Start checkout
    Polar-->>User: Checkout / payment result
    Polar->>Hook: Signed order event
    Hook->>Hook: Verify signature and idempotency
    Hook->>SB: Upsert order / update entitlement
    App->>SB: Read current plan and credits
    SB-->>App: Updated entitlement
```

The deployed implementation must use a durable provider event/order identifier as the idempotency key. The product documentation says a purchase made before first sign-in is associated with the user later using an email-matching flow; that mapping requires strict normalization and collision controls.

### 4.3 Video-to-clip flow

```mermaid
flowchart TD
    A[User submits URL or upload] --> B[Validate source and entitlement]
    B --> C[Create job]
    C --> D[Acquire source media / audio]
    D --> E[Transcript and media signals]
    E --> F[Candidate moments]
    F --> G[AI ranking and metadata]
    G --> H[Render selected clips]
    H --> I[Save clips and cover images]
    I --> J[Update job and clip states]
    J --> K[User previews, edits, downloads]
    K --> L{Publish?}
    L -->|No| M[Completed]
    L -->|YouTube enabled| N[Queue / schedule / publish]
```

### 4.4 Live clipping flow

Live recording and clipping are documented as available in the feature notes from 25 November 2026. The logical lifecycle is: select a channel/live URL, validate plan and credit balance, start recording, periodically identify/render eligible moments, debit according to the published rule, and stop on user request, source termination, allowance exhaustion, or a resource/safety limit. Exact chunking, latency, persistence, and restart recovery are implementation-specific and need source-level verification.

## 5. Deployment view

The repository notes describe independent hosting for the public frontend and the application backend, plus managed identity/data and remote media workers. The following is a platform-neutral deployment view:

```mermaid
flowchart LR
    Browser[User browser]
    CDN[Public frontend hosting / CDN]
    Server[Application host\nFastAPI + signed-in UI]
    Supabase[Supabase\nAuth and account records]
    Polar[Polar]
    Worker[Remote ASR / render worker(s)]
    Ext[Google / YouTube / AI providers]
    Disk[(Persistent app data / media storage)]

    Browser --> CDN
    Browser --> Server
    CDN <--> Supabase
    CDN --> Polar
    Polar --> CDN
    Server <--> Supabase
    Server <--> Worker
    Server <--> Ext
    Server <--> Disk
```

Never copy live host addresses, project IDs, OAuth client IDs, SSH instructions, or credentials into this architecture document. Store environment-specific operational values in a restricted secret/operations system.

## 6. Cross-cutting design rules

1. **User ownership:** derive identity from authenticated server-side context; never trust a user ID supplied in a request body.
2. **State synchronization:** any mutation that changes what the signed-in UI displays must trigger the documented sync counter update.
3. **Untrusted media text:** source transcripts/comments/text must be sanitized and safely wrapped before prompt use and safely encoded before UI rendering.
4. **Provider isolation:** external AI/provider integrations belong behind the central AI integration layer; credentials remain server-side.
5. **Temporary rendering paths:** render to a short temporary directory and then move output into its final location; follow documented path-length constraints on Windows environments.
6. **Plan enforcement:** the backend, not only the frontend, must enforce credits, watermarks, batch limits, quality tiers, and auto-post entitlement.
7. **Idempotent payment processing:** webhook retries must not duplicate orders, plans, or credits.
8. **Operational isolation:** use a separate data directory and port for risky testing; never run destructive tests against production data.

## 7. Architecture decisions requiring confirmation

| Topic | What must be confirmed |
|---|---|
| Database ownership | Which data lives in the application database versus Supabase, and which system is authoritative for each field? |
| Session handoff | Exact authentication protocol from the public site into the signed-in app. |
| Media storage | Local disk versus object storage, lifecycle, URL signing, and backup policy. |
| Queue execution | In-process threads, persistent queue, remote worker, or a mixture; retry and restart semantics. |
| AI providers | Active provider(s), fallback ordering, model configuration, spend/rate limits. |
| Worker protocol | Authentication, payload schema, timeouts, cancellation, and callback/result handling. |
| Credit ledger | Atomic debit/refund mechanism and source of truth. |
| Deployment topology | Current production hosts, domains, regions, TLS termination, and monitoring. Keep sensitive details outside the public repository. |

## 8. Related documents

- [`SRS.md`](SRS.md) — functional and quality requirements.
- [`TEST_PLAN.md`](TEST_PLAN.md) — verification strategy and test scenarios.
- [`SECURITY.md`](SECURITY.md) — secure development and deployment checklist.
- [`AGENTS.md`](AGENTS.md) — contributor-oriented source-code map.
- [`SETUP.md`](SETUP.md) and [`DEPLOY.md`](DEPLOY.md) — environment setup and deployment procedures.
