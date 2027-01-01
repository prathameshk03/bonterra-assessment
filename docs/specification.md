# Bonterra Emergency Assistance Funding

## Engineering Specification

- **Project:** Community Bridge Emergency Assistance Funding
- **Application:** Headless MCP server
- **Status:** Initial specification, used as the implementation baseline
- **Currency:** USD
- **Storage:** Persistent local SQLite database

------------------------------------------------------------------------

## 1. Problem statement and objectives

Community Bridge is a fictional nonprofit that provides financial assistance to participants for essential expenses such as rent, utilities and transportation. It receives grant funding with fixed allocations. Staff currently track assistance requests and payment updates in spreadsheets.

The objective is to build a headless application exposed through the Model Context Protocol (MCP). Authorized staff must be able to look up participants and funds, create assistance requests, approve or reject requests, record simulated payments, retrieve request details and view funding summaries.

### 1.1 Goals

- Support assistance requests for existing participants.
- Support approval and rejection of pending requests.
- Record simulated full payments against approved requests.
- Maintain accurate allocation, committed, paid and available funding values.
- Prevent overspending and duplicate financial effects.
- Enforce role permissions and nonprofit-level data isolation.
- Expose functionality through discoverable MCP tools.
- Provide persistent local storage and reproducible synthetic seed data for two nonprofits.

### 1.2 Non-goals

- Frontend or dashboard development.
- Real banking or payment-provider integration.
- OAuth implementation or production identity infrastructure.
- Remote hosting or cloud deployment.
- A custom AI agent or hosted LLM integration.
- MCP resources and prompts.
- Participant intake and grant application workflows.
- Partial payments, cancellations, refunds and external payment failures.

## 2. Users and permissions

The application supports three staff roles.

| Role | Read records and summaries | Create requests | Approve/reject | Record payments |
| --- | --- | --- | --- | --- |
| Case Worker | Yes | Yes | No | No |
| Program Manager | Yes | No | Yes | No |
| Finance Staff | Yes | No | No | Yes |

All three roles can read the exercise's records and summaries belonging to their own nonprofit. Write permissions are restricted as shown above.

### 2.1 Fixture identity resolution

For this exercise, trusted fixture identities are selected through a launcher or environment configuration. The server resolves the selected identity to a staff record containing:

- Staff ID
- Nonprofit ID
- Role

Missing or unknown identities must be rejected. Tool arguments, prompts and stored text must never grant or modify permissions. Callers must not be able to select another role or nonprofit by supplying tool arguments.

Suggested fixture identities (names are implementation fixtures, not business requirements):

| Fixture identity | Nonprofit | Role |
| --- | --- | --- |
| `cb_caseworker_1` | Community Bridge | Case Worker |
| `cb_manager_1` | Community Bridge | Program Manager |
| `cb_finance_1` | Community Bridge | Finance Staff |
| `np2_caseworker_1` | Nonprofit Two | Case Worker |
| `np2_manager_1` | Nonprofit Two | Program Manager |
| `np2_finance_1` | Nonprofit Two | Finance Staff |

The seed data must contain two nonprofits, each with participants, funds and fixture staff identities.

### 2.2 Nonprofit isolation

Every business record belongs to a nonprofit. Every operation must be scoped to the nonprofit resolved from the trusted caller identity.

- A caller can only retrieve records belonging to their nonprofit.
- A request can only reference a participant and fund belonging to the same nonprofit as the caller.
- Request, participant and fund IDs supplied by a caller must be checked within the caller's nonprofit boundary.
- Cross-nonprofit access must not reveal the existence or details of another nonprofit's records. For inaccessible IDs, the application may return `NOT_FOUND` consistently.

## 3. Functional requirements

Requirement IDs are used by the implementation and test traceability matrix.

### 3.1 Participant and fund lookup

- **FR-01:** Authorized staff can retrieve participants belonging to their nonprofit.
- **FR-02:** Authorized staff can retrieve funding sources belonging to their nonprofit.
- **FR-03:** Lookup results do not expose records belonging to another nonprofit.

### 3.2 Request creation

- **FR-04:** Case workers can create assistance requests for existing participants.
- **FR-05:** A request includes a participant, fund, purpose and positive monetary amount.
- **FR-06:** The participant and fund must belong to the caller's nonprofit.
- **FR-07:** Every newly created request starts in `Pending` status.
- **FR-08:** Creating a request does not reserve funding or change funding balances.
- **FR-09:** Requests cannot be edited after submission.

### 3.3 Request approval

- **FR-10:** Program managers can approve pending requests belonging to their nonprofit.
- **FR-11:** Approval reserves the full requested amount against the associated fund.
- **FR-12:** Approval succeeds only when sufficient available funding exists.
- **FR-13:** Approval and reservation are atomic.
- **FR-14:** Repeated approval attempts do not reserve funds more than once.

### 3.4 Request rejection

- **FR-15:** Program managers can reject pending requests belonging to their nonprofit.
- **FR-16:** Rejection does not change committed, paid or available funding.
- **FR-17:** Rejection of a non-pending request is rejected without changing business state.

### 3.5 Payment recording

- **FR-18:** Finance staff can record simulated payments against approved requests.
- **FR-19:** Payment covers the full approved request amount.
- **FR-20:** A request can be paid only once.
- **FR-21:** Payment moves the amount from committed to paid expenditure without reducing available funding a second time.
- **FR-22:** Payment recording is atomic and cannot produce duplicate financial effects.

### 3.6 Retrieval and funding summaries

- **FR-23:** Authorized staff can retrieve request details and current statuses.
- **FR-24:** Authorized staff can retrieve funding summaries containing allocation, committed, paid and available balances.
- **FR-25:** Retrieved information is scoped to the caller's nonprofit.

## 4. Business rules and financial model

### 4.1 Request states and transitions

The application supports four states: `Pending`, `Approved`, `Rejected` and `Paid`.

| Current state | Action | New state | Funding effect |
| --- | --- | --- | --- |
| Pending | Approve | Approved | Full amount becomes committed |
| Pending | Reject | Rejected | No change |
| Approved | Record full payment | Paid | Committed decreases and paid increases by the same amount |

All other transitions are prohibited. In particular, a pending request cannot be paid, an approved request cannot be rejected, and rejected or paid requests cannot be reopened. Requests cannot be edited after submission. A rejected request, if submitted again, must be represented by a new request.

### 4.2 Funding definitions and calculations

Each fund has a fixed allocation. Its balances are:

- **Allocation:** Original funding allocation.
- **Committed:** Amount reserved for approved but unpaid requests.
- **Paid:** Amount already paid.
- **Available:** Remaining uncommitted funding.

The accounting equation is:

`Available = Allocation - Committed - Paid`

For this exercise, committed and paid values are derived from request records rather than maintained as separately mutable counters:

- `Committed` = sum of `amount_cents` for requests in `Approved` status for the fund.
- `Paid` = sum of `amount_cents` for requests in `Paid` status for the fund.
- `Available` = `allocation_cents - committed - paid`.

The `Payment` record provides payment details and enforces one payment per request. A request only changes to `Paid` in the same database transaction in which its payment record is inserted. Therefore the request status is the accounting classification used for the funding summary, and the payment record is the evidence of the simulated payment operation.

Effects:

- **Create request:** No funding balance changes.
- **Approve:** The full amount moves into committed; available decreases by that amount.
- **Reject:** No funding balance changes.
- **Pay:** The full amount moves from committed to paid; available remains unchanged.

Example: For a fund allocated 10,000, approving a 300 request results in 300 committed, 0 paid and 9,700 available. Paying the request results in 0 committed, 300 paid and 9,700 available.

### 4.3 Financial invariants

- **INV-01:** Monetary values use exact cent-level arithmetic in USD.
- **INV-02:** Amounts must be positive and have no more than two decimal places.
- **INV-03:** Available funding must never be negative.
- **INV-04:** Committed and paid balances must never be negative.
- **INV-05:** A request reserves funding no more than once.
- **INV-06:** A request has no more than one payment.
- **INV-07:** For every fund, `allocation = available + committed + paid`.
- **INV-08:** Invalid or unauthorized operations leave business state unchanged.
- **INV-09:** Payment changes committed and paid by equal and opposite amounts, so available funding does not change during payment.

### 4.4 Monetary representation and validation

Store and calculate monetary values as integer cents. Do not use binary floating-point arithmetic for money.

Examples:

| Amount | Stored value |
| ------ | ------------ |
| 100.00 | 10000 cents  |
| 25.50  | 2550 cents   |
| 0.01   | 1 cent       |

Tool inputs may accept a decimal USD representation, but validation must reject zero, negative values, malformed values and values with more than two fractional digits before converting to integer cents. Avoid silently rounding invalid input.

## 5. Data model

Use SQLite for persistent local storage.

### 5.1 Entities

#### Nonprofit

- `id` (primary key)
- `name`
- `created_at`

#### Staff

- `id` (primary key; also the fixture identity)
- `nonprofit_id` (foreign key)
- `role`
- `created_at` (optional)

#### Participant

- `id` (primary key)
- `nonprofit_id` (foreign key)
- `name`
- `created_at`

#### Fund

- `id` (primary key)
- `nonprofit_id` (foreign key)
- `name`
- `allocation_cents`
- `created_at`

#### Request

- `id` (primary key)
- `nonprofit_id` (foreign key)
- `participant_id` (foreign key)
- `fund_id` (foreign key)
- `purpose`
- `amount_cents`
- `status`
- `created_by` (staff ID)
- `created_at`
- `approved_by` (nullable staff ID)
- `approved_at` (nullable)
- `rejected_by` (nullable staff ID)
- `rejected_at` (nullable)

#### Payment

- `id` (primary key)
- `request_id` (foreign key, unique)
- `nonprofit_id` (foreign key)
- `amount_cents`
- `recorded_by` (staff ID)
- `recorded_at`

**Implementation-level schema refinement:** The implementation stores a non-null `Payment.nonprofit_id` and uses composite foreign keys `(request_id, nonprofit_id)` and `(recorded_by, nonprofit_id)` to enforce that the payment and its recorder belong to the request's nonprofit. This strengthens tenant integrity without changing the business behavior or payment requirements above.

### 5.2 Relationships and constraints

- One nonprofit has multiple staff members, participants and funds.
- One participant can have multiple requests.
- One fund can finance multiple requests.
- Each request references one participant and one fund.
- Each request can have at most one payment.
- The payment table must have a unique constraint on `request_id`.
- Foreign keys must be enabled in SQLite connections.
- Monetary columns must use integer storage and appropriate non-negative checks; request and payment amounts must be positive.
- Request status must be constrained to the four supported values.
- Application-level validation and database constraints should both be
used where practical.

All referenced records must be checked for ownership within the caller's nonprofit. The schema should make invalid cross-nonprofit relationships difficult to represent, for example by using composite uniqueness/foreign-key constraints where practical, alongside explicit service-layer checks.

### 5.3 Source of truth

The request status and amount are authoritative for committed and paid aggregates. The payment table records the one simulated payment associated with a paid request. Payment insertion and request transition to `Paid` must occur in the same transaction. Do not also maintain independently mutable committed or paid counters on the fund row.

## 6. MCP interface

The server exposes eight discoverable tools. Tool descriptions must explain their purpose and important constraints. Inputs and outputs must have explicit schemas and validation.

| Tool | Purpose | Permission | Side effect |
| --- | --- | --- | --- |
| `list_participants` | List/search participants in caller's nonprofit | All roles | None |
| `list_funds` | List/search funds in caller's nonprofit | All roles | None |
| `create_request` | Submit an assistance request | Case Worker | Creates a `Pending` request; no reservation |
| `approve_request` | Approve a pending request | Program Manager | Atomically changes status and reserves funding |
| `reject_request` | Reject a pending request | Program Manager | Changes status; no funding effect |
| `record_payment` | Record full simulated payment | Finance Staff | Atomically inserts payment and changes request to `Paid` |
| `get_request` | Retrieve request details | All roles | None |
| `get_funding_summary` | Retrieve fund allocation and balances | All roles | None |

### 6.1 Proposed input contracts

- `list_participants`: optional `search` string.
- `list_funds`: optional `search` string.
- `create_request`: `participant_id`, `fund_id`, `purpose`, `amount`
(USD decimal input).
- `approve_request`: `request_id`.
- `reject_request`: `request_id`.
- `record_payment`: `request_id`.
- `get_request`: `request_id`.
- `get_funding_summary`: `fund_id`.

The caller's staff identity, role and nonprofit must not be accepted as caller-controlled business arguments. They are resolved from trusted server configuration.

### 6.2 Output contracts

Read tools return structured records limited to the caller's nonprofit. Monetary outputs should be clearly represented in USD, preferably as fixed two-decimal strings, with internal calculations remaining in integer cents.

Mutation tools return a structured result describing the request/payment identifier, resulting status and relevant funding values. Failures return structured errors. Tool output schemas should be explicit and consistent.

### 6.3 Error behaviour

Use consistent error codes:

| Error code | Meaning |
| --- | --- |
| `VALIDATION_ERROR` | Invalid or missing input |
| `NOT_FOUND` | Record does not exist or is inaccessible to caller |
| `FORBIDDEN` | Caller lacks the required role permission |
| `INVALID_STATE` | Operation is not allowed in the current request state |
| `INSUFFICIENT_FUNDS` | Fund cannot cover the requested amount |
| `DUPLICATE_OPERATION` | The requested financial operation has already occurred |
| `INTERNAL_ERROR` | Unexpected application error |

Errors must not disclose another nonprofit's records or sensitive internal information. A failed operation must not partially modify business state.

For a repeated payment attempt, return `DUPLICATE_OPERATION` and, where safe, include the existing payment ID, amount and paid status. Do not create another payment or apply another financial effect. This is duplicate detection; a separate idempotency-key mechanism is not required for the exercise.

### 6.4 Input validation layers and MCP error responses

Input validation occurs at two layers:

- **Framework-level validation:** FastMCP/Pydantic validates tool arguments against the registered input schemas before the tool handler executes. Missing required arguments and incompatible argument types can be rejected at this layer. These errors use the native FastMCP/MCP SDK validation response and are not guaranteed to use the application's JSON error envelope because `_invoke` has not run.
- **Application-level validation:** The tool handler and service layer enforce business rules, including non-blank purpose, valid positive monetary amounts with at most two decimal places, permitted request-state transitions, sufficient funding, staff role permissions and nonprofit ownership. `_invoke` converts caught service and authorization exceptions into MCP `ToolError` responses containing the application's JSON error envelope. Unexpected errors raised during the operation are mapped to `INTERNAL_ERROR`.

With FastMCP 2.14.7 and the MCP Python client over stdio, both categories are tool errors. When the client is called with `raise_on_error=False`, the observed result has `is_error` set and text content. Framework validation text is native validation output; application errors carry JSON text with `code` and `message`. Neither category is returned as successful structured tool content. Framework-level validation text and details are not an application-defined error-code contract.

## 7. Atomicity, concurrency and retry handling

### 7.1 Approval

Approval must run in a database transaction that serializes competing writers. With SQLite, use an appropriate write transaction such as `BEGIN IMMEDIATE`.

Approval sequence:

1. Begin the write transaction.
2. Retrieve the request within the caller's nonprofit.
3. Verify the request is `Pending`.
4. Calculate current available funding from the fund allocation and request-state aggregates.
5. If available funding is less than the request amount, roll back and return `INSUFFICIENT_FUNDS`.
6. Update the request to `Approved`, recording the manager and timestamp.
7. Commit.

Because the write transaction serializes competing writers, a second approval must calculate availability after the first transaction commits. It must not rely on a stale pre-transaction balance. Any error must roll back the operation.

### 7.2 Payment

Payment recording must run in a transaction:

1. Begin transaction.
2. Retrieve the request within the caller's nonprofit.
3. Verify the request is `Approved`.
4. Insert a payment for the full request amount.
5. Update the request to `Paid`, recording the finance staff member and timestamp.
6. Commit.

If either write fails, roll back both. The unique payment constraint provides a database-level safeguard against duplicate payments.

### 7.3 Retry behaviour

Repeated approval or payment calls must not create additional financial effects. If the operation has already completed, return an appropriate duplicate/invalid-state result and preserve the existing state. In particular, a payment retry after an uncertain client response should identify the existing payment when possible.

## 8. Production security approach

Production identity infrastructure is outside the implementation scope. For an HTTP-hosted MCP server, an existing OAuth authorization provider would issue access tokens.

The server would:

1. Receive the access token through the supported authorization mechanism.
2. Validate its signature using trusted provider keys and validate issuer, audience and expiration.
3. Validate relevant identity and authorization claims.
4. Map the authenticated identity to staff membership, nonprofit and business permissions using trusted server-side records.
5. Enforce role-based and nonprofit-level authorization for every tool invocation.

The server must not trust caller-supplied role or nonprofit identifiers, prompts or stored text as authorization evidence.

## 9. Acceptance criteria

- **AC-01:** Creating a valid request produces a `Pending` request and leaves fund balances unchanged.
- **AC-02:** Approving a 300 request against a 10,000 fund results in 300 committed, 0 paid and 9,700 available.
- **AC-03:** Paying that request results in 0 committed, 300 paid and 9,700 available.
- **AC-04:** Rejecting a pending request leaves funding balances unchanged.
- **AC-05:** Approval fails when available funding is insufficient and leaves the request and fund unchanged.
- **AC-06:** Repeated approval cannot reserve funds twice.
- **AC-07:** Repeated payment cannot create a second payment or change funding twice.
- **AC-08:** Invalid state transitions are rejected without business-state changes.
- **AC-09:** Unauthorized role operations are rejected without business-state changes.
- **AC-10:** Staff cannot retrieve or mutate another nonprofit's records.
- **AC-11:** Missing and unknown fixture identities are rejected.
- **AC-12:** Concurrent approvals cannot overspend a fund. For example, if 500 is available and two 400 requests are approved concurrently, at most one succeeds.
- **AC-13:** Monetary calculations remain accurate to the cent; zero, negative and more-than-two-decimal amounts are rejected.
- **AC-14:** Data persists across normal server restarts.
- **AC-15:** A repeatable setup/reset command recreates predictable synthetic data and is separate from normal startup.
- **AC-16:** An automated end-to-end test exercises the actual MCP client/server interface.
- **AC-17:** A reproducible MCP client demonstration discovers tools, creates a request, approves it, records payment and retrieves the final funding summary using the appropriate fixture identities.

## 10. Implementation methodology

Implementation will follow these ordered stages. Each stage has a verification gate.

| Order | Task | Dependency | Completion and verification gate |
| --- | --- | --- | --- |
| 1 | Finalize specification and requirement IDs | None | Specification reviewed and saved before coding |
| 2 | Create project structure, database schema and seed/reset command | 1 | Reset is repeatable; two nonprofits and their fixtures are present |
| 3 | Implement identity resolution and authorization | 2 | Missing/unknown identities, role restrictions and tenant isolation tests pass |
| 4 | Implement participant/fund lookup and request lifecycle services | 2, 3 | Business logic and state-transition tests pass |
| 5 | Implement funding aggregates and transactional approval/payment | 2, 4 | Financial invariants, insufficient funds, retry and concurrency tests pass |
| 6 | Expose MCP tools and stdio server | 3, 4, 5 | Tool discovery, schemas and invocations work through MCP |
| 7 | Run MCP end-to-end demonstration and full verification | 6 | E2E flow and full test suite results recorded |
| 8 | Complete documentation and submission package | 7 | Setup/run/test instructions and traceability are reproducible |

### 10.1 AI coding-agent scope and review

AI coding agents may assist with narrowly scoped tasks. The approved specification is authoritative.

Each delegated task must have:

- A clearly defined scope and expected interfaces.
- Relevant requirement IDs.
- Explicit completion criteria.
- No authority to change business rules without review.
- Automated verification before acceptance.

The engineer remains responsible for reviewing generated changes, checking security and transaction behaviour, running tests and documenting material specification changes. Avoid overlapping agent edits to shared files unless the work is coordinated.

## 11. Open questions and documented assumptions

The following assumptions allow implementation to proceed. They are design assumptions where the business case does not define the detail.

| Area | Assumption |
| --- | --- |
| Participant ownership | Each participant belongs to exactly one nonprofit. |
| Fund ownership | Each fund belongs to exactly one nonprofit. |
| Request ownership | Each request belongs to one nonprofit and references that nonprofit's participant and fund. |
| Request editing | Requests cannot be edited after submission. |
| Resubmission | A rejected request requires a new request. |
| Payment | One full payment per approved request. |
| Currency | USD only. |
| Monetary precision | Maximum two decimal places; no silent rounding. |
| Funding allocation | Fixed throughout the exercise. |
| Audit information | Relevant actor IDs and timestamps are retained; no separate audit ledger is implemented. |
| Payment retries | Duplicate attempts return a duplicate-operation result and existing payment information where possible. |
| Data deletion | No business-record deletion workflow is required. |
| Fixture identity | One trusted fixture identity is selected for each server process through launcher or environment configuration. |

Questions that could be clarified with the business:

- Should rejected requests be eligible for resubmission through a separate workflow?
- Is a detailed append-only financial audit ledger required in a production system?
- Should a payment retry return the existing payment or a duplicate-operation error?
- Can funding allocations change after requests have been approved?
- Are there additional staff permissions or approval limits in the real business process?

These questions do not block this exercise because the assumptions above provide sufficient direction.

## 12. Verification and submission requirements

The submission must contain:

- Initial specification, implementation plan and significant revisions with reasons.
- Working MCP server, documented and pinned dependencies.
- Persistent local storage and synthetic data for two nonprofits.
- Separate, repeatable setup/reset command and normal startup instructions.
- Automated tests, including at least one MCP end-to-end test.
- Reproducible MCP client configuration or demonstration script.
- Requirement-to-implementation-to-test mapping.
- Brief AI workflow evidence with three genuine examples covering requirements/specification, implementation and debugging/verification. Include relevant prompt/context excerpts, resulting suggestions or changes and independent evidence used to verify them. Document corrections where they actually occurred; do not manufacture AI mistakes.
- Actual active time spent, known limitations and deferred work.

Report actual test results, including failed or unrun checks. Written documentation should be approximately three pages, excluding schemas, code and test output.

**Time limit:** Stop after three hours of active work, including specification, AI interaction, implementation and testing. Do not extend the time to add extra features.
