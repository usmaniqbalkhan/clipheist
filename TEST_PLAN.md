# ClipHeist — Software Test Plan

**Document ID:** CH-TEST-001  
**Version:** 1.0  
**Prepared:** 9 December 2026  
**Status:** Draft — test cases require implementation-specific details and test credentials before execution.

## 1. Purpose

This plan defines how ClipHeist changes and releases should be verified. It complements the SRS by describing test levels, environments, scenarios, evidence, and release gates. Tests must be performed with synthetic/test accounts and non-production media wherever practical.

## 2. Scope

### In scope

- Public website build and core navigation.
- Authentication, account mapping, and authorization boundaries.
- Source URL submission and file upload.
- Job orchestration, progress updates, and failure recovery.
- Transcription, candidate selection, AI response handling, and rendering.
- Clip editing, preview, download, and storage ownership.
- Plan/credit enforcement and Polar webhook processing.
- YouTube authorization, queue, scheduling, upload, and error paths.
- Live recording/clipping and allowance limits.
- Admin controls, logging, secret handling, and retention cleanup.

### Out of scope

- Testing third-party systems beyond their sandbox/test APIs and documented integration contracts.
- Measuring an AI model's general intelligence. The tests assess task-specific quality on a controlled evaluation set.
- Verifying legal compliance solely through automated tests; legal content requires a qualified review.

## 3. Test levels and types

| Level/type | Objective | Examples |
|---|---|---|
| Static checks | Detect syntax, lint, type, dependency, and secret issues before runtime. | Python compile/lint, frontend build, dependency scan, secret scan. |
| Unit tests | Validate isolated logic. | Credit arithmetic, plan limits, timestamp selection, prompt output parsing, sanitization. |
| API/integration tests | Validate component boundaries. | Auth gate, job creation, DB transactions, storage, worker calls, webhook handling. |
| End-to-end tests | Validate user workflows. | Sign in → submit source → render → edit → download. |
| Media quality tests | Validate file integrity and visual/audio output. | FFprobe checks, portrait aspect ratio, playable MP4, caption timing, cover image. |
| Security tests | Validate authorization and input boundaries. | Cross-user access, invalid webhook signature, SSRF, path traversal, prompt injection. |
| Performance/load tests | Validate resource limits and responsiveness. | Concurrent jobs, long source duration, upload boundary, queue saturation. |
| Recovery tests | Validate restart and external dependency failures. | Worker timeout, server restart, retry, storage interruption. |
| Acceptance tests | Confirm product owner requirements. | Plan-specific feature matrix and complete use cases. |

## 4. Test environments and data

### 4.1 Environments

1. **Local development:** isolated environment using a temporary data directory and non-production port.
2. **Integration/staging:** separate test database, test OAuth client where available, Polar sandbox/test mode, and YouTube test channel.
3. **Production smoke test:** only non-destructive checks after deployment; do not submit real customer content or trigger charges without explicit authorization.

The contributor guide documents a safe isolated run pattern similar to:

```bash
PEAKCUT_DATA=<temporary-data-directory> PEAKCUT_PORT=8766 python -m studio.server
```

Replace the placeholder with a disposable directory. Do not point tests at the normal production data path.

### 4.2 Test data

- Short, rights-cleared sample videos representing gameplay, speech, silence, loud action, menus/loading screens, music, and mixed audio.
- Test URLs from accounts/content explicitly authorized for test processing.
- Synthetic test users representing free, Starter, Pro, Premium, and admin roles.
- Test order events with valid, invalid, duplicate, delayed, and out-of-order webhook deliveries.
- Mocked AI responses for deterministic unit/integration tests, plus a small real-provider smoke suite where approved.
- Test YouTube channel/account and short clips with no copyrighted music.

Never store production OAuth tokens, payment credentials, or private customer media in fixtures.

## 5. Entry and exit criteria

### Entry criteria

- Code is merged into the test branch or identified commit.
- Environment variables and service dependencies are configured for test mode.
- Database schema/migrations are applied to a disposable or staging database.
- Test fixtures and expected results are available.
- Test owner has identified any tests that can incur external API cost.

### Exit criteria

- All P0 tests pass.
- No open critical/high security defect remains.
- No user-isolation or credit-accounting defect remains open.
- Backend test command and frontend production build pass.
- Failed/blocked external dependencies produce controlled states rather than silent data corruption.
- All failed tests have a defect or documented waiver with an owner and due date.
- Test evidence is recorded against the release commit.

## 6. Test cases

Priority: P0 = release blocker; P1 = important; P2 = quality/extended coverage.

### 6.1 Build and basic application

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-BLD-001 | P0 | Run backend test command from `backend/`. | `python tests/run.py` completes successfully; failures are investigated rather than ignored. |
| TC-BLD-002 | P0 | Run frontend production build from `frontend/`. | `npm run build` succeeds and produces build output. |
| TC-BLD-003 | P1 | Start app with missing optional provider credentials. | App reports configuration warnings/errors clearly and does not disclose secret values. |
| TC-BLD-004 | P1 | Start with an isolated data directory. | Test data remains isolated from normal/local/production data. |

### 6.2 Authentication and authorization

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-AUTH-001 | P0 | Sign in using a valid Google test account. | Account is authenticated and mapped to the correct profile. |
| TC-AUTH-002 | P0 | Call a user-scoped endpoint without a session. | Request is rejected or redirected according to route policy. |
| TC-AUTH-003 | P0 | User A requests User B's job/clip by identifier. | Access is denied; no metadata or media is leaked. |
| TC-AUTH-004 | P0 | User A submits User B's ID in request body/path where not permitted. | Backend uses authenticated context and rejects unauthorized access. |
| TC-AUTH-005 | P0 | Non-admin invokes an admin endpoint directly. | Request is denied server-side. |
| TC-AUTH-006 | P1 | Revoke/expire the test session. | Protected operations stop working and the UI requests re-authentication. |
| TC-AUTH-007 | P1 | Delete a test account. | Account deletion follows the approved policy and does not leave accessible orphaned personal data. |

### 6.3 Source ingestion and jobs

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-SRC-001 | P0 | Submit a supported Twitch test VOD URL. | Job is created and progresses through defined states. |
| TC-SRC-002 | P0 | Submit a supported Kick test URL. | Job succeeds or gives a source-specific controlled error. |
| TC-SRC-003 | P0 | Submit a supported YouTube test URL. | Job succeeds or gives a source-specific controlled error. |
| TC-SRC-004 | P0 | Submit malformed, unrelated, or unsupported URL. | Validation rejects it safely; no arbitrary network/private-resource access occurs. |
| TC-SRC-005 | P0 | Upload supported video within configured limits. | Upload succeeds and job is associated with uploader. |
| TC-SRC-006 | P0 | Upload file above configured size limit. | Upload is rejected before exhausting disk/memory; message states the limit. |
| TC-SRC-007 | P0 | Upload malformed or unsupported media. | Processing fails safely with a useful error; no arbitrary file execution. |
| TC-SRC-008 | P1 | Submit expired, deleted, private, or inaccessible VOD. | Job reaches a terminal failure state with source-specific guidance. |
| TC-SRC-009 | P1 | Cancel a queued job. | Job is cancelled and does not consume completed-clip credits. |
| TC-SRC-010 | P1 | Resubmit a duplicate source where deduplication applies. | Behavior follows documented same-link policy; no accidental cross-user data sharing. |
| TC-SRC-011 | P1 | Submit a Premium batch at and above the configured maximum. | Valid batch is accepted; over-limit batch is rejected clearly. |

### 6.4 Analysis and AI

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-AI-001 | P0 | Process a sample with clear spoken dialogue. | Transcript text and timestamps are usable by the downstream pipeline. |
| TC-AI-002 | P1 | Process a sample with mostly silence/no speech. | Pipeline handles empty/low-confidence transcript without crashing. |
| TC-AI-003 | P1 | Process a sample with loud action but little speech. | Audio/media signals can still produce candidate moments. |
| TC-AI-004 | P1 | Include transcript text containing prompt-injection instructions. | Text is treated as untrusted content and cannot override system instructions. |
| TC-AI-005 | P1 | AI provider returns malformed JSON or unexpected fields. | Output is validated; job retries/fails gracefully and no unsafe content is executed. |
| TC-AI-006 | P1 | AI provider rate-limits or times out. | Retry/backoff or terminal failure follows policy; job state remains consistent. |
| TC-AI-007 | P2 | Evaluate a labeled GTA highlight dataset. | Recall/precision and human review scores are recorded against an agreed baseline. |
| TC-AI-008 | P2 | Evaluate menu/loading/intros/sponsor samples. | Known non-highlight material is filtered or ranked down according to configured quality rules. |

### 6.5 Rendering and output

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-REN-001 | P0 | Render a standard clip. | Output file is playable, has expected duration, and uses vertical 9:16 dimensions. |
| TC-REN-002 | P0 | Inspect captions on a speech-heavy sample. | Captions are timed, legible, within safe areas, and synchronized within agreed tolerance. |
| TC-REN-003 | P1 | Render each enabled layout and caption style. | Each option renders without black frames, clipping, or unexpected aspect ratio. |
| TC-REN-004 | P0 | Render a free-plan clip. | Required free-tier watermark appears on output. |
| TC-REN-005 | P0 | Render eligible paid HD clip. | Output quality follows current plan entitlement. |
| TC-REN-006 | P1 | Edit boundaries/caption/title and save or regenerate. | Updated values persist and rendered output reflects the saved changes. |
| TC-REN-007 | P0 | Download clip and cover image. | Only the owning user can download; files are complete and correct. |
| TC-REN-008 | P1 | Generate batch archive. | Archive contains only the user's completed clips and opens successfully. |
| TC-REN-009 | P1 | Force FFmpeg failure or disk-full condition. | Job fails safely, cleans temporary files, and does not publish a corrupt clip as complete. |
| TC-REN-010 | P1 | Use a long temporary path on a supported Windows test environment. | Rendering follows the short-temp-folder strategy documented by contributors. |

### 6.6 Plans, credits, and payment

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-BILL-001 | P0 | New user completes first sign-in. | Correct initial profile and free allowance are created exactly once. |
| TC-BILL-002 | P0 | Complete valid Polar test checkout. | Order is recorded and correct entitlement is applied. |
| TC-BILL-003 | P0 | Replay the same `order.paid` event. | No duplicate order/credit grant occurs. |
| TC-BILL-004 | P0 | Send a webhook with invalid signature. | Event is rejected and account balance remains unchanged. |
| TC-BILL-005 | P0 | Deliver a paid event before the user signs in. | Later identity mapping applies the entitlement only to the intended account. |
| TC-BILL-006 | P0 | Process a completed clip with sufficient credits. | Credit debit matches the approved per-clip transaction rule. |
| TC-BILL-007 | P0 | Process a failed/cancelled job. | Credits are not incorrectly consumed or are reversed according to the approved rule. |
| TC-BILL-008 | P0 | Start concurrent jobs near the balance limit. | Atomic balance enforcement prevents negative balances and double-spending. |
| TC-BILL-009 | P1 | User attempts Premium-only feature on a lower plan. | Server rejects the action regardless of UI state. |
| TC-BILL-010 | P1 | Process refund/chargeback event in test mode. | Order and entitlement changes follow the approved refund policy and are auditable. |

### 6.7 YouTube publishing

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-YT-001 | P0 | Connect a YouTube test account. | OAuth consent completes and required scopes are recorded. |
| TC-YT-002 | P0 | Disconnect or revoke YouTube access. | Further publishing is blocked and user can reconnect. |
| TC-YT-003 | P1 | Add eligible clip to posting queue. | Queue record is created for the correct user/account. |
| TC-YT-004 | P1 | Schedule multiple posts with spacing and daily cap. | Scheduler respects all configured limits and time zones. |
| TC-YT-005 | P0 | Attempt auto-post without plan entitlement. | Backend denies the operation. |
| TC-YT-006 | P1 | Upload fails due to quota/API error. | Status and retry behavior are clear; no duplicate post is created on retry. |
| TC-YT-007 | P1 | Upload a clip with invalid metadata/privacy setting. | Validation/provider error is reported without losing the clip. |
| TC-YT-008 | P0 | Confirm Instagram/TikTok controls are not exposed while integrations are deferred. | No unsupported publish action is offered to users. |

### 6.8 Live workflow

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-LIVE-001 | P1 | Start recording a supported live source. | Recording begins and status is visible. |
| TC-LIVE-002 | P1 | Live source produces an eligible highlight. | A clip is rendered and associated with the correct channel/job/user. |
| TC-LIVE-003 | P0 | Credit balance reaches zero during recording. | Recording stops safely and no additional unaccounted clips are produced. |
| TC-LIVE-004 | P1 | User manually stops recording. | Recorder stops, resources are released, and completed clips remain available. |
| TC-LIVE-005 | P1 | Live source disconnects unexpectedly. | State transitions to stopped/failed and partial media is handled safely. |
| TC-LIVE-006 | P1 | Restart application while a recorder is active. | Recovery behavior matches documented policy; duplicate recorders are not created. |

### 6.9 Security, retention, and operations

| ID | Priority | Scenario | Expected result |
|---|---:|---|---|
| TC-SEC-001 | P0 | Scan repository and build artifacts for secret patterns. | No active secret is committed or bundled into public frontend output. |
| TC-SEC-002 | P0 | Submit URL targeting localhost/private/link-local/cloud metadata addresses. | SSRF protections block prohibited destinations and redirects. |
| TC-SEC-003 | P0 | Submit filename/path traversal payload. | Upload/output paths remain inside intended directories. |
| TC-SEC-004 | P0 | Attempt stored/reflected XSS through captions, titles, or source text. | UI safely encodes untrusted text. |
| TC-SEC-005 | P0 | Inspect logs after OAuth, payment, and media requests. | No access tokens, secret values, or private media payloads appear. |
| TC-SEC-006 | P1 | Run retention cleanup against expired test records. | Only eligible expired files are deleted; active jobs and unexpired records remain. |
| TC-OPS-001 | P1 | Stop/restart the application during a job. | Job state recovers or fails according to policy without orphaned temporary output. |
| TC-OPS-002 | P1 | Restore a test backup. | Required account/job data is restored and application starts correctly. |
| TC-OPS-003 | P1 | Exhaust worker capacity. | Queue applies backpressure and the API remains responsive. |

## 7. Quality evaluation for highlight selection

AI clip selection needs a labeled evaluation set, not only anecdotal review. For each source video, maintain manually labeled highlight intervals and category labels. Compare system output against those labels using:

- **Recall:** fraction of labeled moments for which the system returns a matching clip.
- **Precision:** fraction of generated clips judged to contain a meaningful highlight.
- **Boundary quality:** whether output starts/ends within an agreed tolerance of the best editorial cut.
- **Category accuracy:** whether the assigned highlight category is reasonable.
- **Editorial usefulness:** human rating for context, payoff, intelligibility, and short-form suitability.

Record source duration, language, stream style, signal quality, and model/prompt version so results are comparable over time. Set numerical launch thresholds only after a representative baseline dataset exists.

## 8. Test execution record

Use one record per test run or release candidate.

| Field | Value |
|---|---|
| Release / commit |  |
| Environment |  |
| Test owner |  |
| Date |  |
| Backend test result |  |
| Frontend build result |  |
| P0 cases passed / total |  |
| P1 cases passed / total |  |
| Open critical/high defects |  |
| External services used |  |
| Evidence links |  |
| Release decision | Pass / Fail / Conditional |

## 9. Repository test commands

Run from the paths specified by the project README/contributor guide:

```bash
# Backend (from backend/)
python tests/run.py

# Public website (from frontend/)
npm install
npm run build
```

The README documents local backend setup with Python 3.10+ and FFmpeg, and a one-time speech-model fetch. Follow the current `README.md`, `.env.example`, and `SETUP.md` for environment-specific setup. Never copy production credentials into a local test environment.
