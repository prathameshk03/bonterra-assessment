# Emergency Assistance Funding

Engineering submission  |  Headless MCP application  |  USD  |  Local SQLite

## 1. Specification

Goal. Provide Community Bridge staff with MCP-accessible workflows to look up participants and funds, create assistance requests, approve or reject requests, record simulated payments, retrieve request details and inspect funding summaries.

Scope. Three staff roles, two synthetic nonprofits, one currency (USD), persistent local SQLite storage and full simulated payments. Frontend, real payment integration, OAuth implementation, hosted deployment, custom AI agent, MCP resources/prompts, intake, partial payments, cancellations, refunds and external payment failures are out of scope.

### Users and permissions

| Role | Read own nonprofit records | Create | Approve / reject | Record payment |
| --- | --- | --- | --- | --- |
| Case Worker | Yes | Yes | No | No |
| Program Manager | Yes | No | Yes | No |
| Finance Staff | Yes | No | No | Yes |

### Requirements

| IDs | Requirement |
| --- | --- |
| FR-01–03 | List/search participants and funds; results are restricted to the caller's nonprofit. |
| FR-04–09 | Case Workers create requests for existing same-nonprofit participants and funds. Requests contain purpose and positive amount, start Pending, reserve no funds and cannot be edited. |
| FR-10–14 | Program Managers approve Pending requests only when the full amount is available. Approval reserves funds atomically and cannot reserve twice. |
| FR-15–17 | Program Managers reject Pending requests only; rejection does not affect balances. |
| FR-18–22 | Finance Staff record one full payment against an Approved request. Payment atomically moves the amount from committed to paid. |
| FR-23–25 | Staff retrieve request details/statuses and funding summaries for their own nonprofit. |

### Business rules and invariants

States: Pending → Approved, Pending → Rejected and Approved → Paid. All other transitions fail. Submitted request details are immutable; a rejected request must be resubmitted as a new request.

Funding: committed = sum of Approved request amounts; paid = sum of Paid request amounts; available = allocation − committed − paid. These totals are derived from request status, not mutable counters. Approval decreases available by the full request amount. Payment decreases committed and increases paid by the same amount, leaving available unchanged.

INV-01–09: use exact USD cents (integer cents in storage); amounts are positive and have at most two decimal places; available, committed and paid cannot be negative; a request reserves at most once and has at most one payment; allocation = available + committed + paid; failed or unauthorized operations leave business state unchanged; payment leaves available unchanged.

### Identity, validation and data

A trusted BONTERRA_STAFF_ID is selected through environment configuration. The server resolves it to staff, role and nonprofit at startup; missing or unknown identities prevent startup. Identity, role and nonprofit are not tool arguments. Every service operation enforces role and nonprofit scope; inaccessible cross-tenant records return NOT_FOUND. SQLite uses foreign keys, composite nonprofit ownership constraints, a submitted-request immutability trigger and a unique payment request_id.

Money is represented as integer cents. Schema-level parsing rejects values that cannot be parsed as the declared Decimal type. Application-level validation rejects non-positive, non-finite, over-precision and out-of-range monetary values. Service-level money conversion also rejects Python float inputs. Validation occurs at two layers. FastMCP/Pydantic checks required arguments and declared types before the handler executes; those failures use the SDK's native validation response. Application-level business validation runs inside the handler and uses the application's structured error contract. With the pinned FastMCP 2.14.7 client over stdio and `raise_on_error=False`, both categories were observed with `is_error=True` and `structured_content=None`; framework errors contain native validation text, while application errors contain a JSON `{code, message}` envelope in text content. Because framework validation happens before `_invoke`, that wrapper cannot normalize framework-level errors.

## 2. Implementation and security approach

### Architecture

| Component | Responsibility |
| --- | --- |
| server.py / identity.py | Start stdio MCP server; resolve trusted fixture identity once at startup. |
| tools/mcp_tools.py | Register eight discoverable MCP tools, validate schemas and delegate to services. |
| services/ | Participant/fund lookup, request lifecycle, authorization, funding calculations and exact-cent conversion. |
| database.py | SQLite schema, connection configuration, foreign keys, ownership constraints and immutability trigger. |
| scripts/reset_db.py | Separate, repeatable setup/reset of two nonprofits and their synthetic fixtures. |
| scripts/demo_client.py | Reproducible three-identity MCP stdio demonstration. |

### MCP interface

| Tool | Purpose / permission | Inputs |
| --- | --- | --- |
| list_participants | Read own participants; all roles | search? |
| list_funds | Read own funds; all roles | search? |
| create_request | Create Pending request; Case Worker | participant_id, fund_id, purpose, amount |
| approve_request | Approve and reserve; Program Manager | request_id |
| reject_request | Reject Pending request; Program Manager | request_id |
| record_payment | Record full payment; Finance Staff | request_id |
| get_request | Read scoped request; all roles | request_id |
| get_funding_summary | Read fund summary; all roles | fund_id |

**Outputs are typed Pydantic results:** participant/fund lists; RequestRecord; RequestMutationResult (request_id, status, funding_summary and payment); FundingSummary (fund_id, fund_name, allocation_usd, committed_usd, paid_usd, available_usd); and PaymentRecord. USD output fields are fixed two-decimal strings. Application-level business errors are MCP tool errors (`is_error=True`) whose text content contains a JSON `{code, message}` envelope; relevant mutation errors may include status/payment. Framework-level schema errors are also MCP tool errors (`is_error=True`), but their text content is native FastMCP/Pydantic validation text. Both were observed with `structured_content=None` using the pinned client and `raise_on_error=False`.

**Error codes:** VALIDATION_ERROR, NOT_FOUND, FORBIDDEN, INVALID_STATE, INSUFFICIENT_FUNDS, DUPLICATE_OPERATION, INTERNAL_ERROR. Repeat approval or payment returns DUPLICATE_OPERATION; repeat rejection returns INVALID_STATE

### Atomicity and concurrency

Approval begins a SQLite BEGIN IMMEDIATE write transaction, retrieves the scoped Pending request, recalculates current funding totals, checks sufficiency, updates status/approver/timestamp and commits. A competing writer waits for the write lock and recalculates after the first transaction commits. Payment inserts the unique payment row and changes the request to Paid in one transaction; either both writes commit or both roll back.

The concurrency test uses separate connections to a file-backed database and instruments the funding-totals read and BEGIN IMMEDIATE attempts. Against a $500 allocation and two $400 requests, it asserts one approval, one Pending request, $400 committed and $100 available. A scratch mutation removing BEGIN IMMEDIATE caused the strengthened test to fail; that mutation was not retained.

### Production security (not implemented)

An HTTP-hosted deployment would act as an OAuth resource server for the existing provider. It would validate token signature, issuer, audience, expiry and relevant claims, then map the authenticated subject to server-side staff membership, nonprofit and business permissions. The same service-layer role and tenant checks would apply to every tool. Caller-supplied role/nonprofit values, prompts and stored text would never be trusted.

### Assumptions and open questions

| Exercise assumption | Business question to resolve |
| --- | --- |
| Fund allocations are fixed. | Can allocations change after approvals? |
| Rejected requests are resubmitted as new requests. | Is linked resubmission needed? |
| Actor IDs and timestamps are sufficient. | Is an append-only audit ledger required? |
| Any Program Manager can approve any amount. | Are approval limits or separation of duties required? |
| Duplicate payment returns a duplicate-operation error with existing payment. | Should retries instead return success? |

## 3. Implementation plan

| Order | Task and dependency | Completion / verification gate |
| --- | --- | --- |
| 1 | Specification and requirement IDs | Reviewed baseline saved before coding. |
| 2 | Schema, seed/reset command (1) | Repeatable reset; two nonprofits and fixture staff. |
| 3 | Identity and authorization (2) | Missing/unknown identity, role and tenant tests. |
| 4 | Lookup and request services (2–3) | Validation, lifecycle and state tests. |
| 5 | Funding, approval and payment transactions (2,4) | Funding, retry, rollback and concurrency tests. |
| 6 | MCP tools and stdio server (3–5) | Schemas, discovery and invocations through MCP. |
| 7 | E2E and full verification (6) | MCP workflow and full test suite. |
| 8 | Documentation and package (7) | Reproducible commands and traceability. |

AI-agent scope/review: delegate bounded tasks with requirement IDs, interfaces and explicit verification gates. Do not allow an agent to redefine business rules. Review authorization, tenant scope, database constraints and transaction boundaries; run tests and inspect whether critical tests fail when protections are removed. Avoid concurrent edits to shared files.

## 4. Acceptance criteria and traceability

| AC | Expected behavior | Implementation / test evidence |
| --- | --- | --- |
| 01 | Create Pending request; no balance change. | services/requests.py · test_create_request_is_pending_and_does_not_reserve_funding |
| 02 | Approve $300 on $10,000: $300 committed; $9,700 available. | services/requests.py, services/funds.py · test_approval_commits_request_and_returns_same_transaction_summary |
| 03 | Pay it: $300 paid; $0 committed; $9,700 available. | services/requests.py · test_payment_records_full_amount_and_returns_same_transaction_summary |
| 04 | Reject Pending request; balances unchanged. | services/requests.py · test_reject_pending_request_without_funding_effect |
| 05 | Insufficient approval fails; request remains Pending. | services/requests.py · test_insufficient_approval_rolls_back_and_leaves_pending_request; boundary: test_request_equal_to_exact_remaining_fund_balance_is_approvable |
| 06 | Repeated approval creates no second reservation. | services/requests.py · test_repeated_approval_returns_duplicate_operation_without_new_effect |
| 07 | Repeated payment creates no second payment/effect. | database.py, services/requests.py · test_payment_retry_returns_duplicate_with_existing_payment; test_payment_request_id_remains_unique |
| 08 | Invalid state transitions leave state unchanged. | services/requests.py · test_reject_non_pending_request_is_invalid_state; test_pending_request_cannot_be_paid; test_rejected_request_cannot_subsequently_be_approved; test_paid_request_cannot_subsequently_be_approved |
| 09 | Wrong-role operations are rejected. | authorization.py · test_role_restrictions; test_only_case_workers_can_create_requests; test_only_finance_staff_can_record_payment; MCP E2E forbidden approval |
| 10 | Cross-nonprofit reads and mutations are blocked. | Scoped services/database · test_inaccessible_request_is_not_found; test_fund_lookup_hides_other_nonprofit; test_create_request_rejects_cross_nonprofit_references; test_finance_staff_cannot_record_payment_for_another_nonprofit_request; test_program_manager_cannot_approve_another_nonprofits_pending_request; test_program_manager_cannot_reject_another_nonprofits_pending_request; MCP E2E also verifies a `cb_caseworker_1` cannot retrieve an `np2` request, while the owning worker still sees it Pending and the fund summary is unchanged. |
| 11 | Missing/unknown identity prevents startup. | identity.py, server.py · test_missing_or_blank_identity_is_rejected; test_unknown_identity_is_rejected; test_stdio_server_rejects_missing_and_unknown_identity |
| 12 | Two $400 approvals cannot overspend $500. | services/requests.py · test_competing_approvals_cannot_overspend_file_backed_fund |
| 13 | Reject zero, negative, malformed and over-precision amounts; preserve cents. | services/money.py · test_create_request_rejects_invalid_money; test_funding_summary_is_derived_from_request_status |
| 14 | Data persists across server processes/restarts. | database.py, server.py · test_stdio_mcp_three_identity_workflow |
| 15 | Reset is separate and repeatable. | scripts/reset_db.py · recorded manual reset-twice verification; no dedicated automated reset-repeatability test |
| 16 | Automated E2E uses actual MCP client/server. | server.py, mcp_tools.py · test_stdio_mcp_three_identity_workflow |
| 17 | Demo discovers tools and completes role-separated workflow. | scripts/demo_client.py · recorded successful stdio demo |

## 5. **Verification results and limitations**

**Recorded final verification after the MCP validation tests were added: 60 tests passed, 2 Authlib deprecation warnings, on Python 3.12.10 (52.22 seconds in the recorded run). The new validation coverage reported 2 passed tests; the existing three-identity MCP E2E test reported 1 passed.** `pip check` **reported no broken requirements and** `git diff --check` **exited 0 (with line-ending conversion advisories). The MCP demonstration completed successfully: it discovered eight tools, recorded a $300 payment and returned $9,700 available. Reset was run twice against a temporary database, which was then cleaned up.**

**Known limitations:** create_request is not idempotent, so an uncertain retry can create another request; framework-level missing/type validation intentionally retains native SDK text rather than the application's JSON error envelope; purpose has no maximum length; scientific notation such as 1e3 is accepted; very precise JSON numeric values may lose precision during JSON number parsing; transitive dependencies are not fully locked. HTTP, OAuth, load and deployment checks were not run.
FastMCP/Pydantic validates MCP arguments against declared schemas before tool handlers execute; application-level validation then enforces business constraints and converts accepted monetary values to integer cents. The MCP Decimal schema accepts decimal strings and JSON numeric values, while the service rejects invalid monetary values, including non-finite, non-positive and over-precision amounts.

**Active time:** approximately three hours, based on recollection; no precise time log was kept. Subsequent review, additional tests and this document consolidation are outside that estimate.

**Significant recorded revisions:** payment records gained nonprofit_id/composite foreign keys for tenant integrity; the concurrency test was strengthened after the original pre-call synchronization failed to demonstrate lock sensitivity.

## 6. AI-assisted workflow

**Requirements/specification:** AI was asked to analyze the brief before coding, identify business rules and ambiguities, then organize agreed behavior into FRs, invariants, acceptance criteria, permissions and testable constraints. These are representative prompt summaries, not verbatim excerpts. I reviewed the resulting specification against the assessment brief and used it as the implementation source of truth.

**Implementation:** Prompt excerpt: “First extract the connection-aware funding summary helper. Then implement and test approve_request. Then implement and test record_payment. Finally implement the synchronized file-backed SQLite concurrency test.” AI assisted with transactional services and tests. I reviewed transaction boundaries, tenant checks, rollback behavior and exact-cent handling against the specification.

**Debugging/verification:** Prompt excerpt: “Use the MCP Python client SDK over stdio.” The first E2E attempt used structuredContent/isError, but FastMCP 2.14.7 exposed structured_content/is_error. I inspected the installed client wrapper, corrected the test and reran verification. A later validation review confirmed that FastMCP/Pydantic errors occur before the handler and cannot be normalized by `_invoke`; the framework and application error paths were tested separately and documented without changing production logic. Separately, the original concurrency test passed too often without the lock; I strengthened synchronization and verified the scratch lock-removal mutation failed.

Setup, reset, run, test and demo commands: see README.md.
