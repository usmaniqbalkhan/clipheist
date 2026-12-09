# ClipHeist — Software Requirements Specification (SRS)

**Document ID:** CH-SRS-001  
**Version:** 1.0 (working baseline)  
**Status:** Draft for engineering and stakeholder review  
**Prepared:** 9 December 2026  
**Product:** ClipHeist  
**Repository:** `usmaniqbalkhan/clipheist`  
**Baseline sources reviewed:** `README.md`, `docs/PRD.md`, `docs/PROJECT_BRIEF.md`, `docs/AGENTS.md`, `docs/FEATURES.md`, and `docs/SETUP.md` as available on 9 December 2026.

> **Important status note:** This SRS is based on the repository's published documentation, not a complete source-code audit or a production acceptance test. “Documented current” means a feature is described as present in the repository's current product notes. It does not certify that the feature works in the deployed environment. Requirements marked **Verify** must be checked against the current implementation and deployment before being treated as release evidence.

## Revision history

| Version | Date | Author | Change |
|---|---|---|---|
| 1.0 | 2026-12-09 | Project documentation draft | Initial requirements baseline compiled from repository documentation. |

## 1. Introduction

### 1.1 Purpose

This Software Requirements Specification defines the functional and quality requirements for ClipHeist. It gives product stakeholders, developers, testers, operators, and future contributors a shared description of the system's intended capabilities, interfaces, constraints, and acceptance conditions. It is a living document and should be updated whenever product behavior or scope changes.

### 1.2 Scope

ClipHeist is a web-based video-clipping application focused initially on GTA 6 streaming content. A user supplies a supported stream/video URL or uploads a video. The system obtains the source media, analyses it to identify candidate highlights, renders selected moments as short vertical videos, and produces supporting metadata such as captions, hooks, titles, descriptions, hashtags, and cover images. Users can review, edit, download, and, where an authorized YouTube account is connected, schedule or automatically publish clips to YouTube Shorts.

The repository describes two user-facing applications:

- A public website built with React and Vite, including the landing and pricing pages.
- A signed-in application UI served by the Python backend from `peakcut-ui/`.

**In scope**

- Google-based sign-in and user/account handling.
- Video URL submission and local video upload.
- Video job creation, status/progress visibility, and job/clip management.
- Audio extraction, speech-to-text, candidate moment detection, AI ranking, and clip rendering.
- Vertical video layouts, captions, cover images, and clip metadata/SEO text.
- Clip review/editing, regeneration, preview, download, and batch download where enabled.
- User plans/credits, checkout integration, and payment webhook processing.
- YouTube account connection and the documented posting queue/scheduling capabilities.
- Live recording and live clipping as described in the feature notes.
- Administration, limits, abuse controls, and AI usage visibility.

**Out of scope for this baseline**

- Direct Instagram and TikTok auto-publishing; repository feature notes say these integrations are hidden/deferred.
- A guarantee that every third-party stream URL can be downloaded; platforms can change access rules or block extraction.
- Ownership or licensing of uploaded/linked source content. Users remain responsible for permission and rights.
- The internal algorithms or AI provider implementation as a fixed design contract. Those are implementation choices and may change.
- Expansion to games other than GTA 6 unless separately approved.

### 1.3 Definitions, acronyms, and abbreviations

| Term | Meaning |
|---|---|
| ASR | Automatic Speech Recognition; converts speech audio into text with timing. |
| AI | Artificial Intelligence. |
| API | Application Programming Interface. |
| Clip | A short video segment generated from a longer source recording. |
| Credit | A unit of a user's plan allowance consumed by eligible processing. The precise debit event must be enforced consistently. |
| Job | A submitted source video and its associated processing workflow. |
| OAuth | Open standard for delegated authorization, used for Google sign-in and YouTube access. |
| SEO kit | Clip-related hook, title, description, and hashtags. |
| SRS | Software Requirements Specification. |
| VOD | Video on Demand; a recorded stream. |
| UI | User Interface. |
| YouTube Shorts | YouTube's short-form video format. |

### 1.4 References

| Reference | Repository location / link | Use |
|---|---|---|
| Project README | [`README.md`](../README.md) | Product summary, repository layout, local run commands. |
| Product Requirements | [`PRD.md`](PRD.md) | Product goals, intended user flow, feature scope, pricing assumptions, and product direction. |
| Project Brief | [`PROJECT_BRIEF.md`](PROJECT_BRIEF.md) | Initial business context and target audiences. |
| Code map / contributor notes | [`AGENTS.md`](AGENTS.md) | Backend modules, execution commands, and contributor rules. |
| Feature disposition | [`FEATURES.md`](FEATURES.md) | PeakCut capabilities retained, hidden, removed, or added for ClipHeist. |
| Setup notes | [`SETUP.md`](SETUP.md) | Environment and deployment relationships; contains operational details that should be access-controlled where necessary. |
| ISO/IEC/IEEE 29148 | Requirements-engineering reference standard | Guidance for requirements quality and traceability; this document is not a claim of formal certification. |

### 1.5 Document overview

Section 2 describes the product and users. Section 3 lists functional requirements. Section 4 specifies external interfaces. Section 5 describes data and business rules. Section 6 defines quality requirements and constraints. Section 7 provides use cases and acceptance criteria. Section 8 records verification and traceability guidance. Section 9 lists unresolved decisions.

## 2. Overall description

### 2.1 Product perspective

ClipHeist is a multi-component web application assembled from a ClipHeist-specific public frontend and a customized PeakCut-derived clipping application. The backend is a Python application using FastAPI, with video acquisition and rendering tools, speech-recognition components, AI-provider integration, and a relational database. The public frontend is a separate Vite/React application. Repository notes also describe Supabase for identity/profile/plan/order-related data, Polar for checkout, Google OAuth/YouTube authorization, Vercel hosting for the public frontend/webhook, an AWS-hosted application backend, and Modal workers for speech/render workloads. Exact production topology is environment-dependent and must be maintained in deployment documentation, not hard-coded here.

### 2.2 Product functions

At a high level, ClipHeist shall:

1. Introduce the product and its plans on a public website.
2. Authenticate users and associate their work with the correct account.
3. Accept a supported video URL or uploaded source file.
4. Create and track processing jobs.
5. Extract media signals and speech transcripts where available.
6. identify and rank candidate highlight moments, with GTA-themed categories/prompts.
7. Render selected segments as vertical videos with captions and a configured layout.
8. Generate supporting metadata and cover art.
9. Let users inspect, edit, regenerate, download, and manage clips.
10. Enforce plan limits and credits.
11. Support authorized YouTube scheduling/publishing for eligible users.
12. Support the documented live-stream recording/clipping workflow, subject to account and resource limits.
13. Provide administrative controls and operational visibility.

### 2.3 User classes

| User class | Goals | Typical permissions |
|---|---|---|
| Visitor | Understand the product and plans; begin sign-in or checkout. | Public pages only. |
| Free user | Test the workflow within trial limits. | Own jobs/clips, limited processing, watermark as configured. |
| Paid streamer | Convert their own streams into clips and publish them. | Features and limits associated with purchased plan. |
| Professional clipper | Process multiple sources and manage workspaces/channels efficiently. | Higher limits and batch features where plan entitlement allows. |
| Administrator | Support accounts, control limits, manage AI settings, investigate abuse, and monitor usage. | Privileged administration. |
| External platform/service | Authenticate, receive uploads/webhooks, or perform processing. | Restricted to the applicable API credentials and scopes. |

### 2.4 Operating environment

- Modern desktop or mobile browser with JavaScript enabled.
- Public website: React/Vite build served from a static hosting platform.
- Application: Python 3.10+ as documented; the README's local setup uses Python 3.12, FastAPI, and FFmpeg.
- Media tools: FFmpeg and yt-dlp; speech recognition is documented using Parakeet/sherpa-onnx, with worker deployment options.
- Data store: SQLite or PostgreSQL in the PeakCut-derived application, plus Supabase-managed application/account/payment-related records as documented.
- External services: Google OAuth/YouTube API, Polar, Supabase, AI provider(s), and optional remote processing workers.

### 2.5 Constraints

- Third-party video platforms can rate-limit, block, alter, or prohibit automated media access. URL support is therefore conditional on the source being accessible and the user's rights/authorization.
- YouTube publishing requires valid user consent, OAuth scopes, tokens, and compliance with current Google/YouTube API policies and quota limits.
- Payments and entitlement updates depend on verified Polar webhook delivery and correct idempotent processing.
- Large video files and long streams require bounded upload, storage, CPU/GPU, queue, and processing-time controls.
- AI output is probabilistic and may be inaccurate, incomplete, offensive, or irrelevant; users need review/edit controls.
- ClipHeist is a third-party product and must not imply official affiliation with Rockstar Games or use protected GTA/Rockstar logos or artwork without authorization.
- The repository contains an upstream PeakCut-derived codebase; the applicable MIT license and notices must be preserved.

### 2.6 Assumptions and dependencies

- Users have rights or permission to process the supplied content and publish derivative clips.
- Supported URLs can be retrieved by the current yt-dlp configuration or another permitted method.
- External services remain available and their credentials/scopes are valid.
- A user account can be mapped consistently between the public frontend, application backend, and account/credit records.
- Runtime directories and generated media storage have sufficient capacity and retention cleanup is operational.
- Plan definitions, prices, and entitlements are maintained in the current pricing configuration. Historical values in the PRD must not be assumed to be live prices.

## 3. Functional requirements

Requirement priority: **P0** = essential for the core product/security; **P1** = important product capability; **P2** = optional or deferred. “Documented current” indicates the repository documentation describes the capability as present; “Verify” means test against code and production before claiming completion.

### 3.1 Public website and discovery

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-WEB-001 | The system shall provide a public landing page explaining the product and its principal workflow. | P0 | Documented current |
| FR-WEB-002 | The system shall provide a pricing page showing current plans, entitlements, and checkout calls to action. | P0 | Documented current; live prices require verification |
| FR-WEB-003 | The public website shall provide navigation to sign-in and the application. | P0 | Documented current |
| FR-WEB-004 | Public pages shall provide current Privacy, Terms, and Acceptable Use content. | P0 | Documented current; legal review required |

### 3.2 Identity and account management

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-AUTH-001 | The system shall allow a user to authenticate using Google sign-in. | P0 | Documented current; verify end-to-end |
| FR-AUTH-002 | The system shall associate each authenticated request and background job with the correct user identity. | P0 | Documented current in contributor rules; verify isolation tests |
| FR-AUTH-003 | The system shall prevent one user from viewing or modifying another user's jobs, clips, settings, or account data. | P0 | Required; verify with negative tests |
| FR-AUTH-004 | The system shall provide account/profile management and a supported account-deletion path. | P1 | Documented in base app; verify ClipHeist behavior |
| FR-AUTH-005 | The system shall protect administrator functions behind an explicit administrative privilege. | P0 | Documented current; verify authorization checks |

### 3.3 Source submission and job management

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-SRC-001 | The system shall accept supported Twitch, Kick, and YouTube video/stream URLs. | P0 | Documented current; platform availability varies |
| FR-SRC-002 | The system shall accept local video uploads through the documented upload flow. | P0 | Documented current |
| FR-SRC-003 | The system shall validate a submitted URL or upload and return a clear error when it cannot be processed. | P0 | Verify error cases |
| FR-SRC-004 | The system shall allow users to configure supported processing options, including clip count, minimum/maximum duration, and source time range where available. | P1 | Documented current |
| FR-SRC-005 | The system shall create a processing job and expose its current state to the owning user. | P0 | Documented current |
| FR-SRC-006 | The system shall prevent duplicate processing of the same source when the documented same-link/reuse behavior applies. | P1 | Documented in feature notes; verify deduplication key and ownership rules |
| FR-SRC-007 | The system shall support batch source submission only for plans entitled to that feature. | P1 | Documented as Premium/PRD capability; verify release status and maximum batch size |
| FR-SRC-008 | The system shall allow an authorized user to cancel an eligible queued or running job. | P1 | Upstream feature noted; verify ClipHeist UI/API exposure |

### 3.4 Media analysis and highlight selection

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-ANL-001 | The system shall inspect source media and obtain the audio/transcript signals required by the configured analysis path. | P0 | Documented current |
| FR-ANL-002 | The system shall use transcript timing and/or audio loudness features to propose candidate highlights. | P0 | Documented current |
| FR-ANL-003 | The system shall use AI ranking/prompts to score or select candidate moments. | P0 | Documented current |
| FR-ANL-004 | The GTA-focused prompt pack shall recognize documented categories such as chase, crash, cops, heist, NPC, stunt, fail, funny, rage, clutch, and other. | P1 | Documented in PRD; exact active prompt set requires verification |
| FR-ANL-005 | The system should avoid or down-rank intros, menus, loading screens, and sponsor reads where detection signals allow. | P1 | Documented product intent; verify detector behavior |
| FR-ANL-006 | The system shall avoid selecting overlapping output clips from the same job unless an explicit product setting permits overlap. | P0 | Documented in PRD; verify |
| FR-ANL-007 | The system should preserve sufficient lead-in before action moments where the configured category requires it. | P2 | Documented design rule; exact offsets are configurable/verify |
| FR-ANL-008 | The system shall treat transcript text and other source-derived text as untrusted input when constructing AI prompts or displaying it in the UI. | P0 | Explicit contributor rule; verify end-to-end |

### 3.5 Clip rendering and editing

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-REN-001 | The system shall render selected moments as vertical 9:16 videos suitable for short-form platforms. | P0 | Documented current |
| FR-REN-002 | The system shall support the documented layout modes, including blurred-fill, zoomed-in, and fill-screen variants where enabled. | P1 | Documented current |
| FR-REN-003 | The system shall generate timed captions and support the documented caption styles. | P0 | Documented current |
| FR-REN-004 | The system shall generate a cover image for each completed clip. | P1 | Documented current |
| FR-REN-005 | The system shall expose a clip score or ranking indicator where available. | P2 | Documented current |
| FR-REN-006 | The user shall be able to preview a generated clip. | P0 | Documented current |
| FR-REN-007 | The user shall be able to edit clip boundaries, captions, hook/title/description, and then save or regenerate where supported. | P1 | Documented current; exact editable fields require verification |
| FR-REN-008 | The user shall be able to download an individual clip and its cover image. | P0 | Documented current |
| FR-REN-009 | The user shall be able to download a job's clips as a batch archive where enabled. | P1 | Documented current |
| FR-REN-010 | The system shall apply a visible watermark to free-tier output where the free plan specifies it. | P0 | Documented product-specific rule; verify render workers remain in sync |
| FR-REN-011 | The system shall apply the output quality permitted by the user's plan. | P1 | Documented in PRD; verify entitlement enforcement (including HD/1080p) |
| FR-REN-012 | The system should support masking configured swear words in captions. | P2 | Listed as a ClipHeist addition; verify actual availability and user control |

### 3.6 Generated metadata

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-META-001 | The system shall generate a hook for each clip. | P1 | Documented current |
| FR-META-002 | The system shall generate a title and description for each clip. | P1 | Documented current |
| FR-META-003 | The system shall generate relevant hashtags for each clip. | P1 | Documented current |
| FR-META-004 | The user shall be able to review and edit generated text before external publication. | P0 | Documented current intent; verify UI/API |

### 3.7 Live recording and clipping

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-LIVE-001 | The system shall allow an authorized user to start recording a supported live stream from the stream/channel workflow. | P1 | Documented current since 2026-11-25 |
| FR-LIVE-002 | The system shall process eligible live content into clips while recording continues, subject to configured constraints. | P1 | Documented current; verify limits and latency |
| FR-LIVE-003 | Live-generated clips shall consume the applicable clip allowance. | P0 | Documented current |
| FR-LIVE-004 | Live recording shall stop or be prevented when the applicable credit balance or configured resource limit is exhausted. | P0 | Documented current; verify graceful stop |
| FR-LIVE-005 | The UI shall show whether a stream is live, recording, processing, stopped, or failed where those states are supported. | P1 | Verify state coverage |

### 3.8 YouTube connection and publishing

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-YT-001 | The system shall allow a user to connect a YouTube account using Google's authorization flow. | P0 | Documented current; verify scopes and consent |
| FR-YT-002 | The system shall allow an eligible user to add approved clips to a posting queue. | P1 | Documented current |
| FR-YT-003 | The posting queue shall support documented scheduling controls such as spacing and daily caps. | P1 | Documented current |
| FR-YT-004 | The user/admin shall be able to configure supported post settings such as privacy and minimum clip score where exposed. | P1 | Documented current in feature notes; verify UI |
| FR-YT-005 | Premium entitlement shall be required for auto-posting if that is the active commercial policy. | P0 | Documented product policy; verify entitlement check |
| FR-YT-006 | The system shall provide understandable status/error reporting for failed or rejected uploads. | P1 | Verify |
| FR-YT-007 | The system shall respect current YouTube API scopes, quotas, content rules, and user-granted permissions. | P0 | Mandatory external constraint |
| FR-YT-008 | The system shall not attempt to publish to Instagram or TikTok through a user-facing integration unless that integration has been explicitly enabled and approved for release. | P0 | Instagram/TikTok presently documented as hidden/deferred |

### 3.9 Plans, credits, and payments

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-BILL-001 | The system shall display the current plan catalog and terms on the pricing page. | P0 | Documented current; verify current production values |
| FR-BILL-002 | The system shall create or associate a user profile and initial free allowance during the documented first-sign-in flow. | P0 | Documented current; verify |
| FR-BILL-003 | The system shall initiate checkout through Polar for paid plans. | P0 | Documented current; active Polar account/links must be verified |
| FR-BILL-004 | The payment webhook shall validate the provider signature before accepting an event. | P0 | Documented current for website webhook; verify all webhook routes |
| FR-BILL-005 | The payment webhook shall process paid orders idempotently, preventing duplicate entitlement grants. | P0 | Required; verify duplicate and retry tests |
| FR-BILL-006 | The system shall apply purchased plan/credit entitlements to the correct user, including the documented email-matching case where purchase precedes sign-in. | P0 | Documented current; verify collision and case-normalization handling |
| FR-BILL-007 | The system shall decrement credits according to the current business rule for completed output clips. | P0 | Documented current rule; exact transaction boundary must be verified |
| FR-BILL-008 | The system shall prevent negative balances and concurrent double-spending of credits. | P0 | Required; verify transactional enforcement |
| FR-BILL-009 | The system shall expose the user's current plan and remaining/total clip allowance in the relevant UI. | P1 | Documented current |
| FR-BILL-010 | The system shall apply refund and chargeback events to orders and entitlements according to the approved commercial policy. | P0 | Policy and implementation require verification |

### 3.10 Administration and observability

| ID | Requirement | Priority | Status from documents |
|---|---|---:|---|
| FR-ADM-001 | Administrators shall be able to inspect/manage accounts using the admin dashboard. | P1 | Documented current |
| FR-ADM-002 | Administrators shall be able to apply per-user limits and abuse protections. | P0 | Documented current |
| FR-ADM-003 | Privileged AI provider settings shall be accessible only to authorized administrators. | P0 | Documented current |
| FR-ADM-004 | The system shall record AI usage/token information used by the usage view. | P2 | Documented current |
| FR-ADM-005 | The system shall provide enough job/error information for support and troubleshooting without exposing secrets or other users' content. | P1 | Verify logging controls |
| FR-ADM-006 | User-visible state changes shall cause the application's synchronization mechanism to notify or reveal updated state to the correct user. | P1 | Explicit contributor rule (`ctx.bump()` / `/api/sync`); verify all mutation paths |

## 4. External interface requirements

### 4.1 User interface

- The public website and authenticated application are separate frontends and may be deployed independently.
- The public site includes the landing and pricing experiences.
- The signed-in UI is documented as a plain HTML/CSS/JavaScript application in `peakcut-ui/index.html`, served by the backend.
- UI messages should use clear, plain language and identify actionable errors.
- User-visible features must reflect the user's current account permissions and plan.
- The application should preserve the documented ClipHeist visual identity and not reintroduce removed PeakCut promotional elements.

### 4.2 Software interfaces

| Interface | Purpose | Key requirements |
|---|---|---|
| Google OAuth / Supabase Auth | Sign-in and identity | Validate tokens, exact redirect URIs, least-privilege scopes, session expiry. |
| YouTube Data API | Connect account, upload/schedule clips, retrieve supported metrics | User consent, valid token storage, quota handling, revocation handling. |
| Polar | Checkout, order events, refunds/chargebacks where supported | Signature verification, idempotency, event reconciliation. |
| Supabase | Auth/profile/plan/order/waitlist data as documented | Restrict service-role keys to server-side use; enforce database policies. |
| yt-dlp | Retrieve permitted remote source media | Pin/maintain supported version and handle platform-specific failures. |
| FFmpeg / Pillow | Extract, transform, caption, and render media | Validate input; constrain resources and output paths. |
| Speech-recognition engine / worker | Produce transcript and timing | Worker authentication, bounded payloads, timeout/retry behavior. |
| AI provider | Rank candidates and generate copy | Server-side credentials, prompt-injection defenses, output validation, cost limits. |
| Database | Persist jobs, users, settings, and application metadata | Backups, migrations, ownership checks, transaction safety. |

### 4.3 Communication interfaces

- Browser-to-server traffic shall use HTTPS in deployed environments.
- Provider callbacks/webhooks shall be received only over the configured secure endpoint.
- Remote worker communication shall use authenticated requests and encrypted transport when crossing a network boundary.
- CORS and allowed-origin settings shall be restricted to required application origins.

## 5. Data requirements and business rules

### 5.1 Conceptual data entities

The logical model includes the following concepts. This is a conceptual inventory, not a substitute for the actual SQL schema.

| Entity | Description | Key relationships |
|---|---|---|
| User/Profile | Authenticated identity and product account attributes. | Owns jobs, settings, credits/orders, and connected accounts. |
| Job/Source | Submitted URL or upload and its processing state/options. | Belongs to one user; produces zero or more clips. |
| Clip | Rendered segment, timing, score, status, and media references. | Belongs to one job and one owning user. |
| Clip metadata | Caption, hook, title, description, hashtags, and cover reference. | Associated with one clip. |
| Credit balance/ledger | Purchased allowance, usage, adjustments, and refunds. | Belongs to a user; changes must be auditable. |
| Order | Provider order/payment event and mapped entitlement. | Maps to a user directly or through the approved identity-matching process. |
| Connected account | OAuth account/token metadata and permissions. | Belongs to one user; tokens are secret data. |
| Posting schedule/item | Queue item, target account, planned time, and publish result. | References an eligible clip and connected account. |
| Channel/Creator workspace | Streamer/channel source configuration and live/posting rules. | Belongs to a user. |
| Usage/Job event | Processing/AI usage and state-transition information. | Belongs to a user/job and supports operations. |

### 5.2 Business rules

1. A user may access only resources owned by that user, except where a privileged administrator operation is explicitly authorized.
2. A paid plan must be granted only after a verified payment event or a documented administrator adjustment.
3. Payment event processing must be idempotent; webhook retries must not duplicate credits or orders.
4. Credit debits must be atomic and auditable. The implementation must clearly define whether a debit occurs per successfully rendered clip, at reservation time, or another explicit event. The PRD describes one credit per finished clip; this should be the default acceptance rule unless formally changed.
5. A free-plan watermark and other plan restrictions must be applied consistently across all rendering paths, including remote workers.
6. Live recording must stop safely when its allowance or configured resource limit is exhausted.
7. Content-derived text is untrusted. It must not be interpreted as system instructions, executable markup, or trusted metadata.
8. Users are responsible for having the rights and permissions required to download, transform, and publish source content.
9. Plan names, pricing, credit amounts, batch limits, duration limits, and refund rules must be read from the current approved configuration; historical launch pricing in older documents is not authoritative.
10. Temporary source files, intermediate media, and generated output must follow the configured retention policy. The PRD proposed a 72-hour deletion window; verify whether this policy is implemented and disclose the actual policy to users.

### 5.3 Data retention and deletion

- The system shall publish an accurate retention policy for uploaded sources, intermediate files, generated clips, account data, and logs.
- Automated cleanup shall not delete a file while a valid job, download, or retention obligation still depends on it.
- Account deletion shall remove or anonymize personal data according to the approved policy and applicable law, while retaining only records required for legitimate legal/financial obligations.
- Backups shall have documented retention and deletion windows.

## 6. Non-functional requirements

The following are proposed measurable acceptance targets. If current infrastructure cannot meet them, the owner should set realistic production targets and record the approved change rather than silently omitting verification.

### 6.1 Performance and scalability

| ID | Requirement | Proposed acceptance measure |
|---|---|---|
| NFR-PERF-001 | The application shall provide a responsive UI for normal navigation and job polling. | Under the agreed test load, 95th-percentile application API response time for non-media requests should be no more than 2 seconds, excluding third-party provider latency. |
| NFR-PERF-002 | Media processing shall execute asynchronously and shall not block ordinary web requests for the duration of a full video render. | A long-running job is created and tracked while unrelated API requests remain responsive. |
| NFR-PERF-003 | The system shall enforce configurable limits on source duration, file size, concurrent jobs, batch size, and worker resources. | Boundary and overload tests return controlled errors or queue work without exhausting the host. |
| NFR-PERF-004 | The system shall make completed clips available incrementally when supported by the pipeline. | A clip is visible/downloadable after its render completes without waiting for all clips in the job. |

### 6.2 Reliability and availability

| ID | Requirement | Proposed acceptance measure |
|---|---|---|
| NFR-REL-001 | Job state shall survive an application restart to the extent supported by the persistent job store. | Restart during queued/running work and confirm jobs recover, fail clearly, or resume according to documented policy. |
| NFR-REL-002 | Worker/provider failures shall produce a recorded, user-understandable failure state and shall not leave a job indefinitely pending. | Simulated timeout/worker crash transitions to retry or terminal failure within configured limits. |
| NFR-REL-003 | Webhook processing shall tolerate retries and out-of-order events safely. | Duplicate/replayed event tests do not duplicate entitlements. |
| NFR-REL-004 | Backups and restore procedures shall be documented for persistent account/job data. | Restore drill is completed in a non-production environment. |

### 6.3 Security and privacy

| ID | Requirement | Proposed acceptance measure |
|---|---|---|
| NFR-SEC-001 | All secrets shall be stored outside tracked source files and delivered through environment variables or secret files with restricted access. | Repository secret scan and deployment review show no live credentials committed. |
| NFR-SEC-002 | Every user-scoped operation shall enforce server-side ownership checks. | Cross-account read/write tests fail with 401/403 or equivalent. |
| NFR-SEC-003 | Administrator operations shall require server-side role authorization. | Non-admin users cannot invoke admin endpoints directly. |
| NFR-SEC-004 | Webhooks shall validate signatures and reject invalid or stale events as supported by the provider. | Forged signature tests are rejected. |
| NFR-SEC-005 | OAuth tokens and payment credentials shall be encrypted or stored in an appropriately protected secret store and never logged. | Storage and logging inspection confirms protected handling. |
| NFR-SEC-006 | User-supplied URLs, filenames, text, and uploaded files shall be validated and handled as untrusted input. | SSRF/path traversal/prompt-injection and malformed-file test cases are reviewed. |
| NFR-SEC-007 | The application shall use HTTPS in production and secure cookie/session settings. | Automated TLS and cookie configuration checks pass. |
| NFR-SEC-008 | Logs shall avoid unnecessary personal data, access tokens, full secrets, and private source content. | Log review finds no sensitive credential/content leakage. |

### 6.4 Usability and accessibility

- Core workflows should be understandable without technical knowledge.
- Processing states should distinguish queued, downloading, analysing, rendering, completed, cancelled, and failed states where applicable.
- Error messages should state what failed and a reasonable next action without exposing internal stack traces.
- Forms and controls should be keyboard accessible, have labels, and expose status changes to assistive technology.
- Captions and generated text should be editable before publication.

### 6.5 Maintainability and portability

- Runtime configuration shall be centralized and documented; no environment-specific secrets or personal paths shall be hard-coded.
- Backend changes shall be accompanied by relevant automated tests and run through `python tests/run.py` as documented.
- Frontend changes shall pass the production build.
- The PeakCut MIT license and required attribution notices shall be preserved.
- AI providers and remote workers should be replaceable through well-defined boundaries where practical.

### 6.6 Compatibility

- The public site and dashboard shall support current stable versions of major browsers (Chrome, Edge, Firefox, Safari) subject to a defined test matrix.
- Uploaded and retrieved media shall be handled only for formats/codecs supported by the current FFmpeg build; unsupported content must fail clearly.

## 7. Use cases and acceptance criteria

### UC-01: Generate clips from a video URL

**Primary actor:** Signed-in user.  
**Preconditions:** User is authenticated, has an available allowance, and has permission to use the source content.

**Main flow:**
1. User pastes a supported Twitch, Kick, or YouTube URL.
2. User selects available options such as clip count, clip duration, or source time range.
3. User submits the job.
4. System validates the request, checks user entitlement/limits, and creates a job.
5. System retrieves/processes the source, identifies moments, and renders clips.
6. UI displays job progress and completed clips as they become available.
7. User previews a clip, edits text or timing where supported, and downloads it.

**Alternates/errors:** Invalid URL; inaccessible or expired VOD; unsupported source; insufficient credits; queue overload; transcription/AI/render failure; user cancellation. Each must produce a safe and understandable state.

**Acceptance criteria:** A valid test source generates at least one playable vertical clip, with the correct owner, expected metadata, and correct credit accounting. An inaccessible source produces a clear failure and does not incorrectly debit completed-clip credits.

### UC-02: Upload a local video

**Primary actor:** Signed-in user.

**Acceptance criteria:** A supported upload is accepted within configured size/duration limits, progress/status is visible, and the resulting clips are associated only with the uploading user. Oversized, malformed, or unsupported files are rejected safely.

### UC-03: Purchase a plan

**Primary actor:** Visitor or signed-in user.

**Main flow:** User selects a current plan, completes Polar checkout, and the verified order event is recorded and mapped to the correct account. The account UI then reflects the entitlement.

**Acceptance criteria:** Valid paid order grants the correct plan exactly once; replaying the webhook does not add duplicate credits; an invalid webhook does not change the account; a purchase-before-sign-in case is mapped according to the documented identity policy.

### UC-04: Publish a clip to YouTube

**Primary actor:** Eligible signed-in user.

**Preconditions:** User has connected a YouTube account and granted required scopes; the clip is eligible and the plan permits the requested action.

**Acceptance criteria:** A user can enqueue an approved clip with permitted schedule settings. The system reports queued, uploaded, or failed status, respects configured daily caps, and handles revoked/expired authorization without exposing tokens.

### UC-05: Record and clip a live stream

**Primary actor:** User with an eligible channel/workspace and sufficient allowance.

**Acceptance criteria:** Recording begins for a supported live source; progress/recording state is visible; generated live clips are attributed to the correct user; credits are accounted for; and the recorder stops safely at the configured limit or on user request.

### UC-06: Administrator manages an account

**Primary actor:** Administrator.

**Acceptance criteria:** An authorized administrator can inspect and apply documented limits. A non-administrator attempting the same API operation is denied. Every administrative credit or entitlement adjustment is attributable and auditable.

## 8. Verification and traceability

### 8.1 Verification methods

- **Test:** Execute automated or manual test cases and record results.
- **Inspection:** Review source, configuration, documentation, or stored data.
- **Analysis:** Evaluate logs, metrics, resource use, or data consistency.
- **Demonstration:** Show the feature operating in a controlled environment.

### 8.2 Minimum release verification

A release candidate should not be accepted until:

1. Backend automated tests pass using the documented command.
2. The frontend production build completes successfully.
3. Authentication, user isolation, admin authorization, and session expiry are tested.
4. Source URL and upload flows are tested with valid, invalid, blocked, and oversized inputs.
5. A complete processing job is tested from submission through render and download.
6. Credit accounting is tested for success, failure, cancellation, retries, and concurrent jobs.
7. Polar webhook signature validation and idempotency are tested in a sandbox/test environment.
8. YouTube connect, queue, publish failure, token revocation, and quota handling are tested with a test channel.
9. Live recording stops safely on cancellation and exhausted allowance.
10. Retention cleanup, backups, restore, and secret-handling checks are performed.

### 8.3 Traceability summary

| Requirement groups | Primary verification |
|---|---|
| FR-WEB | UI tests / browser walkthrough |
| FR-AUTH | Auth integration tests / cross-user security tests |
| FR-SRC | API tests / media integration tests |
| FR-ANL | Golden-source evaluation set / analysis tests |
| FR-REN | Render tests / media probe / visual inspection |
| FR-META | Output schema tests / manual editorial review |
| FR-LIVE | Live-source integration tests / stop-limit tests |
| FR-YT | OAuth and YouTube sandbox/test-channel tests |
| FR-BILL | Polar sandbox webhooks / database reconciliation |
| FR-ADM | Role-based authorization tests / admin walkthrough |
| NFR-* | Security, performance, recovery, accessibility, and operational checks |

## 9. Open decisions and verification items

The following must be resolved before this SRS is treated as an approved production baseline:

1. **Current production plan catalog:** Confirm active plan names, prices, credit counts, HD allowance, batch limits, auto-post entitlement, and refund terms. PRD pricing is explicitly historical/launch-period information.
2. **Identity boundary:** Document the exact sign-in/session/token relationship between the React site, Supabase Auth, and the PeakCut-derived application.
3. **Credit transaction rule:** Confirm precisely when credits are reserved/debited/refunded, including partial renders, cancellation, retries, and live clipping.
4. **Batch processing:** Confirm whether multi-link submission is enabled in the current release, for which plans, and at what maximum.
5. **Media retention:** Confirm whether the proposed 72-hour automatic deletion is implemented and what exceptions apply.
6. **AI provider configuration:** Reconcile the providers named in older PRD material with the provider(s) and fallback(s) active in deployment.
7. **Remote workers:** Confirm which speech and rendering jobs run locally versus on Modal or another worker, including authentication, timeout, and retry rules.
8. **Live processing limits:** Confirm supported sources, maximum recording duration, maximum simultaneous streams, and failure-recovery behavior.
9. **YouTube compliance:** Confirm the currently approved scopes, API quota, verification status, and publishing restrictions.
10. **Refunds/chargebacks:** Confirm the event-handling policy and whether credit reversals are automatic or manual.
11. **Performance targets:** Baseline real processing speed, queue latency, concurrent-user capacity, and cost per stream-hour.
12. **Legal review:** Have Privacy, Terms, Acceptable Use, copyright/takedown, and user content-permission language reviewed for intended operating jurisdictions.

## 10. Approval

| Role | Name | Approval / date |
|---|---|---|
| Product owner | To be assigned | Pending |
| Engineering owner | To be assigned | Pending |
| QA / test owner | To be assigned | Pending |
| Security / operations reviewer | To be assigned | Pending |

---

**Maintenance rule:** Update this SRS in the same pull request as any material behavior, plan-entitlement, security, data-retention, or external-integration change. Keep requirement IDs stable; mark retired requirements as deprecated rather than reusing their IDs.
