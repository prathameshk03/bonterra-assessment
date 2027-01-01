# AI-assisted workflow evidence

This document records how I used AI throughout the assessment, from requirements engineering and technical decision-making to implementation, debugging and verification. I reviewed AI suggestions against the specification and verified implementation behavior through project tests. Business requirements remained governed by the original assessment and the collaboratively developed specification. The specification transparently identifies the payment `nonprofit_id` and composite foreign keys as an implementation-level schema refinement.

## 1. Collaborative requirements engineering and specification development

**Context and objective.** Before implementation, I worked with AI to turn the original Bonterra Emergency Assistance Funding assessment into a complete, structured and testable engineering specification. This involved more than summarizing the assessment. We progressively developed the requirements through discussions, technical questions, alternative approaches, trade-off analysis and refinement of ambiguous business and engineering details.

**Representative AI prompts.**
The following are summaries of the key instructions used during requirements development, not verbatim transcripts:

Example 1 — Initial requirements analysis
Prompt summary, not verbatim:

Asked AI to review the Bonterra take-home assessment, break down the expected functionality and identify the business rules, technical requirements, constraints and ambiguities before implementation. Explicitly instructed it not to start coding.

Example 2 — Challenge assumptions and clarify business rules
Prompt summary, not verbatim:

Asked AI to examine how funding should behave across request submission, approval, rejection and payment. Discussed whether submitting a request should reserve funds, how committed and available balances should be calculated and how competing approvals should be handled.

Example 3 — Turn requirements into an implementation-ready specification
Prompt summary, not verbatim:

Asked AI to organize the agreed requirements into functional requirements, invariants, acceptance criteria, role permissions, MCP contracts and testable engineering constraints, while separating assumptions and out-of-scope functionality.

**AI contribution.** AI helped decompose the assessment into functional requirements, business rules, role-based permissions, financial invariants, acceptance criteria, technical constraints, assumptions and out-of-scope capabilities. We progressively organized these into stable requirement categories and IDs: FR for functional requirements, INV for invariants and AC for acceptance criteria.

We discussed the engineering implications of the requirements in detail, including trusted fixture identity, nonprofit-level tenant isolation, request lifecycle and state transitions, exact-cent monetary representation, funding calculations, approval-time reservation of funds, atomic financial operations, SQLite transaction boundaries, concurrency safety, database integrity and MCP tool contracts. AI helped identify edge cases, compare possible approaches and surface risks that needed to be addressed before implementation.

**My review and decisions.** I actively challenged assumptions and evaluated the proposed approaches rather than accepting generated recommendations automatically. We discussed how approval should reserve the full requested amount, why submission should not reserve funds, how available funding should be calculated, how competing approvals should be prevented from overspending and how tenant isolation should apply across operations. I also made or approved decisions concerning trusted identity resolution, deterministic list ordering, transaction boundaries, full-payment-only behavior and the evidence required to demonstrate concurrency safety.

As requirements became clearer, I worked with AI to refine their wording and resolve ambiguities. I reviewed the resulting specification to ensure that business behavior, security boundaries and technical expectations were explicit and testable. It became the authoritative source for implementation, preventing subsequent AI-assisted work from silently redefining requirements.

**Requirement traceability and implementation planning.** We organized the requirements so that functional behavior, invariants and acceptance criteria could be traced through implementation and verification. The specification then provided the basis for the dependency-ordered implementation plan, which grouped the work into seven implementation tasks with completion criteria and verification gates. The requirement-to-test mapping subsequently connected the requirements to their implementation locations and automated or manual evidence.

**Independent evidence.** `docs/specification.md` records the resulting requirements, invariants, acceptance criteria, technical contracts and implementation methodology. `docs/implementation-plan.md` records the dependency-ordered execution plan and verification gates. `docs/requirement-test-mapping.md` maps the requirements to implementation and test evidence. `AGENTS.md` establishes the specification as the source of truth for subsequent AI-assisted development.

## 2. Scoped implementation: approval and payment transactions

**Context and objective.** I scoped the service task to atomic approval and full payment while retaining the existing service interfaces, authorization and tenant checks.

**Prompt excerpt:** “First extract the connection-aware funding summary helper. Then implement and test `approve_request`. Then implement and test `record_payment`. Finally implement the synchronized file-backed SQLite concurrency test.”

**AI contribution.** AI assisted with implementing transaction-aware funding summaries, atomic approval and payment operations, rollback handling and safe duplicate-payment responses. I reviewed these changes against the service interfaces and requirements.

**My review and decisions.** I required existing service behavior, request immutability, tenant isolation and full-payment-only semantics to remain intact. I specified `BEGIN IMMEDIATE` for approval and payment, required funding summaries to use the mutation transaction's connection, and required rollback tests for both payment insertion failure and request status update failure. I required synchronized, competing operations on separate connections to a file-backed database; sequential calls were not acceptable concurrency evidence. I also reviewed exact-cent money handling, request immutability, tenant isolation and status-derived funding totals, and requested focused tests for those rules.

**Concurrency test correction.** The first version synchronized the workers before they entered the approval operation. That did not prove that the workers overlapped at the funding-read/lock boundary: removing `BEGIN IMMEDIATE` still allowed the test to pass in most runs. I replaced that weak setup with synchronization around the funding-totals read and instrumentation that observes the two approval workers using separate SQLite connections. With `BEGIN IMMEDIATE` in place, the test verifies that one of two competing $400 approvals succeeds against a $500 fund allocation, the other request remains Pending, and the final available balance is $100. I also checked the test against a scratch copy with `BEGIN IMMEDIATE` removed; the strengthened test failed, exposing the missing serialization protection. The scratch mutation was not retained. The corrected test was then run repeatedly as a stability check, but repeat runs are not separate tests.

**Independent evidence.** `test_approval_commits_request_and_returns_same_transaction_summary`, `test_insufficient_approval_rolls_back_and_leaves_pending_request`, `test_payment_records_full_amount_and_returns_same_transaction_summary`, both payment rollback tests, and `test_competing_approvals_cannot_overspend_file_backed_fund` and the additional state-transition tests in `tests/test_state_gaps.py` exercise these boundaries using SQLite. See `tests/test_funding.py` and `tests/test_concurrency.py`.

## 3. Debugging and MCP verification

**Context and objective.** I needed the E2E test to exercise the actual MCP client/server interface over stdio using separate processes with trusted identities.

**Prompt excerpt:** “Use the MCP Python client SDK over stdio.”

**AI contribution.** The initial E2E test implementation attempted to read `structuredContent` and `isError` from the FastMCP client wrapper. The installed FastMCP 2.14.7 wrapper exposes `structured_content` and `is_error`, so the first run showed an `AttributeError`.

**My review and decisions.** I inspected the installed client source and returned object and confirmed this was a test/client-wrapper API mismatch, not a server-side business-logic defect. I identified the mismatch and directed the correction to use the wrapper's snake-case fields. I then reviewed the discovered tool schemas and required assertions for exact input properties, required/optional fields and key output properties based on the schemas returned by that FastMCP version. Those assertions are in `tests/test_mcp_e2e.py`.

The validation review also confirmed that FastMCP/Pydantic rejects missing required arguments and incompatible types before the tool handler executes. `_invoke` cannot normalize errors raised before handler execution. I documented and tested framework-level and application-level validation separately rather than adding custom error-handling infrastructure.

**Independent evidence.** The process-level E2E test launches separate servers with Case Worker, Program Manager and Finance Staff identities, discovers tools and completes the workflow over stdio. The latest recorded Python 3.12.10 run passed all 60 tests, including the validation and process-level MCP tests.

## Active time, limitations and deferred work

**Approximate active engineering time:** Approximately 3 hours, based on my good-faith recollection of the time spent across specification review, implementation, AI-assisted development and verification. I did not maintain a precise time log, so this is an estimate rather than a measured duration.

Implemented scope is the local fixture-backed assessment: SQLite persistence, three roles, request lifecycle, exact-cent funding summaries, simulated full payments, stdio MCP tools and tests. It does not include production identity infrastructure, real payment processing, an append-only audit ledger, refunds, cancellations, mutable allocations, hosted transport, deployment or load testing. The fixture identity environment variable is not production authentication. Business questions and production recommendations remain those documented in `docs/specification.md`.

## Final verification record

Commands were run with the primary project `.venv`:

- `python --version`: Python 3.12.10.
- `python -m pip check`: `No broken requirements found.`
- `python -m pytest -q`: 60 passed, 2 Authlib deprecation warnings, in 52.22s.
- `git diff --check`: exit 0; no whitespace errors. Git printed line-ending conversion advisories for working-copy files.
- Temporary-database demo verification: The existing seeded database was created outside the repository, and the demo exited 0, discovered 8 tools, completed a $300.00 payment and reported $0.00 committed, $300.00 paid and $9,700.00 available. The temporary database was cleaned up. Earlier manual verification also ran the reset command twice and retained the expected counts: 2 nonprofits, 6 staff, 6 participants and 4 funds.

Checks not performed: production OAuth/HTTP, real payment integration, deployment and load behavior; these are outside the implemented assessment scope.
