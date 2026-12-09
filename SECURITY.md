# ClipHeist — Security and Privacy Engineering Checklist

**Version:** 1.0  
**Prepared:** 9 December 2026  
**Status:** Baseline checklist; not a penetration-test report or legal opinion.

## 1. Purpose

This document records the minimum security controls expected for ClipHeist's public website, authenticated application, media-processing pipeline, payment integration, and publishing integrations. It should be used during code review, release preparation, and incident response.

## 2. Security boundaries

ClipHeist handles account identities, uploaded/linked media, generated content, OAuth tokens, payment events, and user-specific credit balances. The primary trust boundaries are:

1. Browser to public website and application backend.
2. Public website to Supabase and Polar.
3. Polar to the webhook endpoint.
4. Application backend to database/storage.
5. Backend to media download tools, FFmpeg, ASR workers, and AI providers.
6. Backend to Google/YouTube APIs.
7. One user's data and jobs versus another user's data and jobs.

Treat all values crossing these boundaries as untrusted until validated and authorized.

## 3. Secrets and credentials

- Store server-side secrets only in the deployment secret manager, environment variables, or protected `*_FILE` mounts supported by the application.
- Never commit Supabase service-role/secret keys, Polar webhook secrets, Google OAuth client secrets, YouTube refresh tokens, AI provider keys, SSH private keys, or worker shared secrets.
- Do not put private keys or service-role credentials in `VITE_*` variables. Vite-prefixed values are exposed to browser code at build time.
- Public OAuth client IDs and publishable/anonymous frontend keys may be visible by design, but they must still be constrained by origin, redirect URI, database policy, and provider configuration. They are not substitutes for server-side authorization.
- Redact secrets from logs, exception traces, screenshots, documentation, issue reports, and support exports.
- Rotate any credential that may have been committed, shared, or exposed. Removing a secret from the latest commit is not enough; review Git history and revoke/replace the credential with the provider.
- Restrict access to production environment files, deployment dashboards, worker secrets, and database consoles using least privilege and MFA.

### Repository hygiene action

The existing setup guide refers to a Google OAuth client-secret JSON file in the repository root and documents a few environment-specific infrastructure details. Before public release or further sharing:

1. Check whether any client-secret JSON, `.env`, service-account file, private key, or database dump is tracked by Git.
2. If a real credential was ever committed, revoke/rotate it and inspect repository history; do not rely only on adding it to `.gitignore`.
3. Keep public operational docs free of live IPs, personal SSH paths, project-specific identifiers, and access instructions that would make infrastructure easier to target.
4. Confirm `backend/data/`, model files, uploaded videos, generated clips, and runtime databases are excluded from Git unless an explicitly sanitized fixture is intended.

Useful local checks (run from repository root):

```bash
# Show tracked paths with potentially sensitive names
 git ls-files | grep -Ei '(^|/)(\.env|.*secret.*|.*credential.*|.*private.*key.*|id_rsa|.*service.?account.*)'

# Review ignore rules and tracked environment files
 git check-ignore -v .env backend/.env
 git ls-files '*.env' '*.pem' '*.key' '*client_secret*' '*service-account*'

# Search for common secret-like patterns (review matches manually; avoid printing secrets into shared logs)
 git grep -n -I -E 'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|client_secret|service_role|webhook_secret|refresh_token'
```

These commands are triage checks, not a complete secret scanner. Run a dedicated secret scanner across the full Git history and rotate exposed credentials.

## 4. Authentication and authorization

- Derive the acting user from validated server-side session context. Do not trust `user_id`, `owner_id`, or similar identity fields supplied by the client.
- Perform an ownership check on every job, clip, channel, upload, download, schedule item, and settings operation.
- Apply administrator authorization at the backend/API layer, not only by hiding UI controls.
- Use the narrowest OAuth scopes required for sign-in and YouTube publishing; do not request publishing scopes merely to authenticate a user.
- Validate OAuth state/nonce and redirect URIs; use exact allowlists rather than wildcard redirects.
- Handle token expiry, revocation, and disconnect by disabling the affected integration and prompting a fresh authorization flow.
- Configure secure, HttpOnly, SameSite cookies and appropriate session expiry where cookie sessions are used.
- Rate-limit authentication, upload, job creation, and sensitive account endpoints.

## 5. Payment webhook controls

- Verify each Polar webhook signature using the server-side secret and the provider's official verification algorithm.
- Reject invalid signatures before any account/order/credit mutation.
- Use a stable provider event/order identifier as an idempotency key.
- Handle duplicate, delayed, and out-of-order events safely.
- Validate product/price identifiers and map only approved catalog items to entitlements.
- Do not trust the checkout redirect or client-side success message as proof of payment.
- Keep an auditable ledger for grants, debits, refunds, chargebacks, and administrator adjustments.
- Ensure a purchase-before-sign-in mapping cannot accidentally grant benefits to the wrong account; define email normalization and collision handling.

## 6. Media ingestion and processing

### 6.1 URL safety

- Accept only supported schemes and expected platform URL patterns.
- Block loopback, private, link-local, reserved, and cloud metadata IP ranges, including after DNS resolution and redirects.
- Re-check redirect destinations; do not permit a public URL to redirect into a private network.
- Apply connection/read timeouts, maximum redirects, download byte limits, source-duration limits, and concurrency caps.
- Run downloaders and media tools with least privilege and without unnecessary access to the host filesystem or network.

### 6.2 Upload safety

- Do not trust file extension or browser MIME type; probe actual media content.
- Generate server-side filenames and store files outside the web root.
- Prevent path traversal, symlink escape, archive extraction traversal, and overwrite of other users' files.
- Enforce size, duration, codec, resolution, and resource limits before expensive processing.
- Scan or sandbox risky inputs where practical; keep FFmpeg and yt-dlp updated.
- Use short temporary directories for render intermediates and clean them on success, failure, and cancellation.

### 6.3 AI and transcript safety

- Treat transcript, chat, title, description, subtitles, and source metadata as untrusted user/content data.
- Do not concatenate source-derived text into privileged system instructions.
- Apply explicit delimiters and prompt-injection-resistant handling, as reflected by the contributor notes for `brain._safe` and `brain._text`.
- Validate AI responses against a schema and allowed categories before using them.
- Escape generated and source-derived text before rendering in HTML.
- Limit prompt length, output length, retries, and spend per job/user.
- Do not send source content to an AI provider unless the product privacy notice and provider configuration permit it.

## 7. Storage, privacy, and retention

- Define retention periods for source files, intermediate audio, transcripts, generated clips, cover images, job records, logs, and backups.
- Publish the actual policy; do not rely on an old PRD proposal as proof that a 72-hour cleanup is active.
- Restrict downloads to authenticated owners or authorized expiring links.
- Encrypt storage and backups where supported; restrict object-store buckets and local data-directory permissions.
- Prevent directory listing and public indexing of user media.
- Make account deletion and data export behavior consistent with the published privacy policy and applicable law.
- Retain payment records only as needed for financial/accounting obligations and according to the approved policy.
- Minimize sensitive data in analytics and logs.

## 8. External integrations and supply chain

- Pin or control versions of Python/npm dependencies and update security fixes promptly.
- Review dependency provenance and licenses, including the inherited PeakCut MIT notice.
- Use separate credentials for development, staging, and production.
- Restrict CORS, CSP, allowed origins, callback URLs, and webhook routes.
- Validate TLS certificates and require HTTPS in production.
- Apply quotas/rate limits to AI, video-platform, and worker integrations.
- Record provider failures without logging access tokens or entire private payloads.
- Keep Instagram/TikTok publishing disabled until the integration has been formally approved, tested, and documented.

## 9. Logging, monitoring, and incident response

At minimum, record:

- Authentication failures and account/role changes.
- Job state transitions, durations, and terminal failure categories.
- Credit ledger changes and payment event identifiers (not secrets or full payment credentials).
- YouTube authorization/publishing outcomes without storing tokens in logs.
- Worker failures, queue saturation, disk usage, and processing resource use.
- Administrative changes and security-sensitive configuration changes.

Logs should include correlation IDs and timestamps, use access controls, and follow a retention policy. Define an incident process covering credential revocation, session invalidation, webhook/worker isolation, preservation of relevant logs, notification obligations, and post-incident review.

## 10. Release security checklist

- [ ] Full-history secret scan completed; any exposed credentials rotated.
- [ ] No secret or private key is tracked or included in frontend bundles.
- [ ] Google OAuth redirect URIs and allowed origins are restricted to intended environments.
- [ ] Supabase row-level/database policies and server-side service-role usage reviewed.
- [ ] Cross-user job, clip, download, and channel access tests pass.
- [ ] Admin API authorization tests pass.
- [ ] Polar signature and idempotency tests pass.
- [ ] URL SSRF, redirect, upload-size, path-traversal, and malformed-media tests pass.
- [ ] AI prompt-injection and output-validation tests pass.
- [ ] OAuth token storage, revocation, and log redaction reviewed.
- [ ] HTTPS, cookie flags, CORS, and security headers reviewed.
- [ ] Retention cleanup and account deletion behavior verified.
- [ ] Database/media backups and restore procedure tested.
- [ ] Monitoring and incident contacts/runbook are current.

## 11. Known review priorities

The repository setup notes contain a reference to a Google client-secret JSON file in the repository root. Confirm whether the file is tracked or contains a live credential. If it was committed to a public repository, rotate the Google OAuth client secret and review Git history immediately. The setup document also includes operational topology details; keep future public documentation at the logical level and move sensitive operational values to restricted configuration/secret stores.

This document is a checklist, not evidence that the listed controls are already implemented. Each item should be assigned, tested, and recorded during a security review.
