# Implementation Plan

This plan follows [`specification.md`](specification.md), which remains authoritative. It records implementation recommendations without changing the approved business requirements. Application work should begin only after this plan and the specification have been reviewed and approved.

The seven implementation tasks consolidate and reorganize the eight methodology stages in Section 10 of the specification into dependency-aware work packages. This planning structure does not replace or supersede the specification's methodology or requirements.

## 1. Project setup, schema, and repeatable seed

- **Objective:** Establish the Python 3.12 project, pinned compatible dependencies, SQLite schema, and separate repeatable reset/seed command. Normal server startup must preserve existing contents.
- **Requirements:** Data model and constraints; INV-01–08; AC-11, AC-14, AC-15.
- **Files:** `requirements.txt`, `.gitignore`, `src/bonterra/config.py`, `src/bonterra/database.py`, `src/bonterra/models/schemas.py`, `scripts/reset_db.py`, `data/.gitkeep`.
- **Dependencies:** None.
- **Completion criteria:** Seed two nonprofits, each with participants, funds, and fixture staff. Define straightforward foreign keys, uniqueness constraints, and appropriate checks. Add composite foreign-key constraints for nonprofit ownership where they materially improve integrity without unnecessary schema complexity. Use per-operation connections, enable foreign keys on each connection, and configure a bounded busy timeout. Reset is repeatable; regular startup does not reset data.
- **Verification gate:** Run the reset/setup command more than once and inspect that predictable fixture records and relationships are present; confirm normal initialization preserves existing records.

## 2. Trusted fixture identity and authorization

- **Objective:** Resolve a trusted fixture staff identity at process startup and enforce role and nonprofit access in service operations.
- **Requirements:** Fixture identity resolution, permissions, nonprofit isolation; FR-01–06, FR-10, FR-15, FR-18, FR-23–25; AC-09–11.
- **Files:** `src/bonterra/identity.py`, `src/bonterra/authorization.py`, `tests/conftest.py`, `tests/test_authorization.py`.
- **Dependencies:** Task 1.
- **Completion criteria:** Document one environment variable used to select the process identity. Missing or unknown identity fails startup. Caller arguments cannot set staff identity, role, or nonprofit. All service operations enforce permissions and ownership, returning `NOT_FOUND` for inaccessible IDs without cross-tenant disclosure.
- **Verification gate:** Verify missing/unknown identity rejection, permitted and forbidden role operations, and read/write isolation across both nonprofits.

## 3. Lookup, request lifecycle, and funding aggregates

- **Objective:** Implement participant/fund lookup, request creation/rejection/retrieval, validation, and status-derived summaries.
- **Requirements:** FR-01–09, FR-15–17, FR-23–25; INV-01–09; AC-01, AC-04, AC-08, AC-13.
- **Files:** `src/bonterra/services/participants.py`, `src/bonterra/services/funds.py`, `src/bonterra/services/requests.py`, `tests/test_requests.py`, `tests/test_funding.py`.
- **Dependencies:** Tasks 1–2.
- **Completion criteria:** Store and calculate money in integer cents. Derive committed from `Approved` requests and paid from `Paid` requests; do not maintain mutable balance counters. Validate positive amounts with at most two decimal places. Requests start Pending, are immutable after submission, and rejection does not affect balances. Choose deterministic ordering for lists and document it; keep the small fixture result sets unpaginated. Read and mutation outputs use consistent, explicit schemas.
- **Verification gate:** Verify ownership and role rules, zero/negative/malformed/over-precision inputs, pending creation, valid/invalid transitions, rejection balance neutrality, and exact-cent summaries.

## 4. Atomic approval and payment

- **Objective:** Implement race-safe approval and atomic full payment recording, including retry behavior.
- **Requirements:** FR-10–14, FR-18–22; INV-03–09; AC-02–08.
- **Files:** `src/bonterra/services/requests.py`, `src/bonterra/database.py`, `tests/test_funding.py`.
- **Dependencies:** Tasks 1–3.
- **Completion criteria:** Approval uses `BEGIN IMMEDIATE`, checks request state and calculates current availability within that write transaction, then updates status and approver metadata. Insufficient funds leaves state unchanged. Payment insertion and request transition to Paid share one transaction; `Payment.request_id` is unique. Repeated approval returns a consistent duplicate/invalid-state result without a second reservation. A safe duplicate-payment response includes existing payment information where possible. Failures roll back all related writes.
- **Verification gate:** Verify approval balances, insufficient funds, retry/state outcomes, one-payment enforcement, and rollback on write failure.

## 5. Genuine competing-approval concurrency test

- **Objective:** Demonstrate that competing approvals cannot overspend through actual overlapping database operations.
- **Requirements:** FR-10–13; INV-03, INV-05, INV-07–08; AC-12.
- **Files:** `tests/conftest.py`, `tests/test_concurrency.py`.
- **Dependencies:** Tasks 1 and 4.
- **Completion criteria:** Use a file-backed SQLite test database, independent database connections, concurrent threads or processes, and synchronization that creates overlapping approval attempts. For a fund with $500 available and two separate Pending requests of $400 each, exactly one approval succeeds, the other request stays Pending, committed equals $400, available equals $100, and no duplicate reservation occurs. Sequential approval calls do not count as concurrency evidence.
- **Verification gate:** Run the synchronized concurrent test and assert both request states and the final funding summary after both workers complete.

## 6. MCP tools, stdio server, and three-identity E2E

- **Objective:** Expose all specified operations over MCP and verify the real client/server flow across the role boundary.
- **Requirements:** MCP interface and errors; AC-16–17.
- **Files:** `src/bonterra/tools/mcp_tools.py`, `src/bonterra/server.py`, `scripts/demo_client.py`, `tests/test_mcp_e2e.py`.
- **Dependencies:** Tasks 2–4.
- **Completion criteria:** Expose the eight specified discoverable tools with explicit validation and structured output/error schemas. Use consistent mutation output schemas. Support stdio and keep application logs separate from protocol output. The demo and automated E2E launch separate MCP server processes with trusted Case Worker, Program Manager, and Finance Staff environment configurations, all connected to the same persistent SQLite database. No MCP argument can switch identity. The flow creates a request, approves it, pays it, and reads the final funding summary.
- **Verification gate:** Use the MCP client SDK to discover tools and run the multi-process role-separated flow end to end; confirm the final balances and identity-specific authorization behavior.

## 7. Documentation, traceability, and final verification

- **Objective:** Complete reproducible run/setup instructions and submission evidence, then report actual verification results and time.
- **Requirements:** Implementation methodology and verification/submission requirements; AC-01–17.
- **Files:** `README.md`, `docs/requirement-test-mapping.md`, `docs/AI_WORKFLOW.md`.
- **Dependencies:** Tasks 1–6.
- **Completion criteria:** Document setup, normal startup, reset, tests, and MCP demonstration. Map each requirement to implementation and tests. Include three genuine AI workflow examples (requirements/specification, implementation, debugging/verification), independent evidence, developer-reported active time (mark it approximate when no precise log exists), limitations, and deferred work. Do not alter the specification without identifying the exact proposed change and reason.
- **Verification gate:** Follow the documented commands in a clean/reproducible setup where practical; record actual pass/fail/unrun results and ensure evidence describes only work actually performed.

## Clarifications and implementation risks

- Fixture identity is fixed for each server process using one documented environment variable; missing or unknown values prevent startup.
- Lists are deterministic and unpaginated for the synthetic fixture dataset; the chosen order will be documented.
- Service-layer authorization and ownership checks are required even when database constraints also protect tenant relationships.
- Approval serialization depends on `BEGIN IMMEDIATE` and checking current aggregate balances inside the transaction. A sequential test cannot establish the concurrency requirement.
- Payment status and payment row must commit or roll back together. The unique request payment constraint is a second line of protection, not a replacement for the transaction.
- Exact environment-variable spelling, deterministic sort key, busy-timeout duration, and compatible pinned dependency versions are implementation choices to document during Task 1; they do not change business behavior.

## Documentation deliverables

`docs/requirement-test-mapping.md` and `docs/AI_WORKFLOW.md` were created under Task 7. No application functionality or dependencies are added as part of preparing this plan.
