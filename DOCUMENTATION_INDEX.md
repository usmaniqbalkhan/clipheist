# ClipHeist Documentation Index

This page is the entry point for product, engineering, testing, and operations documentation.

## Core product and engineering documents

| Document | Audience | Purpose |
|---|---|---|
| [`SRS.md`](SRS.md) | Product, engineering, QA, stakeholders | Functional requirements, quality requirements, business rules, use cases, acceptance criteria, and open decisions. |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Developers, architects, operations | Logical components, repository map, integrations, data flows, deployment view, and architecture questions to verify. |
| [`TEST_PLAN.md`](TEST_PLAN.md) | QA, developers, release owner | Test levels, environment, sample cases, release criteria, and test record. |
| [`SECURITY.md`](SECURITY.md) | Developers, operations, security reviewers | Secret management, identity, payment, media ingestion, AI safety, retention, and release checklist. |

## Existing project documents

| Document | Purpose |
|---|---|
| [`../README.md`](../README.md) | Product overview, repository layout, local run instructions, and quick links. |
| [`PRD.md`](PRD.md) | Product goals, audience, feature scope, positioning, and commercial assumptions. Review dates/prices before treating them as current. |
| [`PROJECT_BRIEF.md`](PROJECT_BRIEF.md) | Original project and business context. |
| [`AGENTS.md`](AGENTS.md) | Contributor notes, backend module map, and development rules. |
| [`FEATURES.md`](FEATURES.md) | Feature disposition between upstream PeakCut and ClipHeist. |
| [`SETUP.md`](SETUP.md) | Environment setup and service configuration. Keep access to operational details appropriately restricted. |
| [`DEPLOY.md`](DEPLOY.md) | Deployment process. |
| [`POLAR.md`](POLAR.md) | Polar product and checkout configuration notes. Do not expose secrets. |
| [`polar-api-reference.md`](polar-api-reference.md) | Polar API integration notes. |
| [`PEAKCUT_README.md`](PEAKCUT_README.md) | Upstream PeakCut documentation retained for reference. |

## Recommended documentation maintenance

1. Keep this index updated when adding or renaming documents.
2. Update the SRS whenever user-visible behavior, plan entitlements, or business rules change.
3. Update the architecture document when components, data ownership, workers, or integration boundaries change.
4. Add automated tests for new functional/security requirements and link them to stable requirement IDs.
5. Review setup/deployment documentation before publishing it; never include credentials, private keys, or unnecessary infrastructure identifiers.
6. Review prices and plan limits against the live checkout configuration instead of copying historical values from the PRD.
