# MCP Tool Contracts

This document describes the contracts exposed by the current implementation in `src/bonterra/tools/mcp_tools.py`. Input types and output fields are based on the registered FastMCP functions and the Pydantic models in `src/bonterra/models/schemas.py`. Business errors are based on the service-layer exceptions and their handling in `_invoke`.

## Shared conventions

### Identity and nonprofit scope

The server resolves one trusted staff identity at startup from `BONTERRA_STAFF_ID`. The value must identify a seeded row in the `staff` table. The resolved `staff_id`, `nonprofit_id` and role are captured by the registered tools for the lifetime of that server process.

No tool accepts `staff_id`, `identity`, `role` or `nonprofit_id` as an input. Callers use separate server processes/configurations when exercising different staff identities.

All participant, fund and request reads are scoped to the configured identity's nonprofit. Cross-nonprofit records are treated as inaccessible and are returned as `NOT_FOUND`, rather than revealing that the record exists. Role checks apply to the operations listed below; read tools do not require a particular staff role.

### Roles

| Role | Allowed tools |
|---|---|
| Case Worker | `list_participants`, `list_funds`, `create_request`, `get_request`, `get_funding_summary` |
| Program Manager | `list_participants`, `list_funds`, `approve_request`, `reject_request`, `get_request`, `get_funding_summary` |
| Finance Staff | `list_participants`, `list_funds`, `record_payment`, `get_request`, `get_funding_summary` |

### Money representation

`create_request.amount` is a positive USD decimal amount. The tool annotation is `Decimal`; callers can provide a JSON decimal string such as `"300.00"` or a JSON number such as `300.5` (the numeric value `300.5` was accepted in a direct tool call). The service converts the amount to integer cents for storage and calculations. Amounts must be finite, positive and have no more than two fractional decimal places. Values exceeding SQLite's supported integer range are rejected. Do not interpret the Decimal annotation as a guarantee that JSON floating-point number inputs are rejected.

Money fields returned by tools are strings formatted with exactly two decimal places, without a currency symbol, for example `"300.00"`. The internal representation is integer cents; the public output fields are USD decimal strings, not integer-cent fields.

### Request statuses and transitions

The statuses are `Pending`, `Approved`, `Rejected` and `Paid`.

Supported transitions:

- New request: `Pending`
- `Pending` → `Approved` (Program Manager)
- `Pending` → `Rejected` (Program Manager)
- `Approved` → `Paid` (Finance Staff)

There are no transitions out of `Rejected` or `Paid`. A request is immutable after creation except for the status and the corresponding approval/rejection metadata. Approval reserves the full amount; payment records the full approved amount. Partial payments are not supported.

### Output and errors

Successful tool calls return the Pydantic output model declared in the tool signature. Depending on the MCP client, this may be surfaced as structured content.

Business exceptions caught by `_invoke` are raised as MCP `ToolError` values whose message is compact JSON with at least:

```json
{
  "code": "ERROR_CODE",
  "message": "Human-readable explanation"
}
```

Some duplicate-operation errors include additional fields such as `status` or `payment`.

The service's `ValidationError` is mapped to `VALIDATION_ERROR`. This is distinct from malformed MCP arguments that fail FastMCP/Pydantic input-schema validation before the tool function runs. Those framework-level argument validation failures do not pass through `_invoke` and therefore are not guaranteed to use the JSON error envelope above. The project tests distinguish these response categories over stdio without treating the framework's complete validation string as a stable project contract.

## Validation and Error Response Behavior

FastMCP 2.14.7 validates required arguments and compatible types against each registered tool schema before dispatching to its handler. The application's `_invoke` wrapper cannot catch a failure that occurs before the handler executes.

Observed with the pinned FastMCP client over stdio and `raise_on_error=False`, framework-level and application-level failures both return an MCP tool error (`is_error` is `true`, `structured_content` is `null`, and content contains text). Their text differs: framework errors contain native FastMCP/Pydantic validation output, while application errors contain the application's JSON error envelope. Framework errors are not guaranteed to contain an application error code or JSON envelope.

| Scenario | Validation layer | Expected behavior |
| --- | --- | --- |
| Missing required argument (`purpose`) | Framework | Native SDK validation error text; no application JSON envelope is guaranteed. |
| Wrong argument type (`participant_id` is a number) | Framework | Native SDK validation error text; no application JSON envelope is guaranteed. |
| Blank purpose | Application | `is_error: true`; text contains JSON with `VALIDATION_ERROR` and `Purpose is required`. |
| Zero or negative amount | Application | `is_error: true`; text contains JSON with `VALIDATION_ERROR`. |
| Excess decimal precision | Application | `is_error: true`; text contains JSON with `VALIDATION_ERROR`. |
| Insufficient funds | Application | `is_error: true`; text contains JSON with `INSUFFICIENT_FUNDS`. |
| Wrong staff role | Application | `is_error: true`; text contains JSON with `FORBIDDEN`. |
| Cross-nonprofit access | Application | `is_error: true`; text contains JSON with `NOT_FOUND`. |

The framework rows are tested using omitted and incompatible MCP arguments. Application rows are tested over the same MCP stdio interface and assert the application code and relevant message. The tests also check that rejected create, approval and cross-nonprofit operations do not change business state.

## Tool reference

### 1. `list_participants`

**Purpose:** List participants belonging to the configured staff member's nonprofit. Results are ordered by name (case-insensitive), then participant ID.

**Authorized roles:** Case Worker, Program Manager, Finance Staff.

**Input:**

| Field | Type | Required | Constraints / default |
|---|---|---:|---|
| `search` | `string \| null` | No | Optional substring filter on participant name. Defaults to `null`; whitespace-only input is treated as no filter. |

Example:

```json
{"search": "Avery"}
```

**Output:** Array of `ParticipantRecord` objects.

| Field | Type |
|---|---|
| `participant_id` | `string` |
| `name` | `string` |

Example:

```json
[
  {"participant_id": "cb_participant_1", "name": "Avery Morgan"}
]
```

**Errors:** `VALIDATION_ERROR` if the service receives a non-string search value. Invalid argument types rejected by FastMCP/Pydantic are framework-level validation failures.

### 2. `list_funds`

**Purpose:** List funds belonging to the configured staff member's nonprofit. Results are ordered by name (case-insensitive), then fund ID.

**Authorized roles:** Case Worker, Program Manager, Finance Staff.

**Input:**

| Field | Type | Required | Constraints / default |
|---|---|---:|---|
| `search` | `string \| null` | No | Optional substring filter on fund name. Defaults to `null`; whitespace-only input is treated as no filter. |

Example:

```json
{"search": "Emergency"}
```

**Output:** Array of `FundRecord` objects.

| Field | Type |
|---|---|
| `fund_id` | `string` |
| `name` | `string` |
| `allocation_usd` | `string` |

Example:

```json
[
  {
    "fund_id": "cb_emergency_fund",
    "name": "Emergency Assistance Fund",
    "allocation_usd": "10000.00"
  }
]
```

**Errors:** `VALIDATION_ERROR` if the service receives a non-string search value. Invalid argument types rejected by FastMCP/Pydantic are framework-level validation failures.

### 3. `create_request`

**Purpose:** Create a new assistance request in `Pending` status. Creation does not reserve funding.

**Authorized role:** Case Worker.

**Input:**

| Field | Type | Required | Constraints |
|---|---|---:|---|
| `participant_id` | `string` | Yes | Non-empty after trimming; participant must belong to the configured nonprofit. |
| `fund_id` | `string` | Yes | Non-empty after trimming; fund must belong to the configured nonprofit. |
| `purpose` | `string` | Yes | Must be a non-empty string after trimming. The current service does not impose a maximum length. |
| `amount` | `Decimal` | Yes | Positive finite USD decimal, at most two fractional decimal places and within SQLite's integer-cent range. JSON decimal strings and numeric values are accepted; for example, the numeric value `300.5` was accepted. |

Example:

```json
{
  "participant_id": "cb_participant_1",
  "fund_id": "cb_emergency_fund",
  "purpose": "Emergency housing support",
  "amount": "300.00"
}
```

**Output:** `RequestMutationResult`.

| Field | Type | Notes |
|---|---|---|
| `request_id` | `string` | Newly generated request ID. |
| `status` | `RequestStatus` | Always `Pending` on creation. |
| `funding_summary` | `FundingSummary \| null` | `null` on creation. |
| `payment` | `PaymentRecord \| null` | `null` on creation. |

Example:

```json
{
  "request_id": "generated-request-id",
  "status": "Pending",
  "funding_summary": null,
  "payment": null
}
```

**Errors:**

- `FORBIDDEN` if the configured identity is not a Case Worker.
- `VALIDATION_ERROR` for blank IDs or purpose, invalid amount, non-positive amount, excess decimal precision or an amount outside the supported integer range. Missing required arguments are rejected by FastMCP/Pydantic before the tool function runs and are not guaranteed to use the project's `VALIDATION_ERROR` envelope.
- `NOT_FOUND` if the participant or fund does not exist in the configured nonprofit.
- `INTERNAL_ERROR` for an unexpected failure.

### 4. `approve_request`

**Purpose:** Approve a `Pending` request and reserve its full amount against the associated fund. The operation uses a write transaction and checks current availability before changing status.

**Authorized role:** Program Manager.

**Input:**

| Field | Type | Required | Constraints |
|---|---|---:|---|
| `request_id` | `string` | Yes | Non-empty after trimming; request must belong to the configured nonprofit. |

Example:

```json
{"request_id": "existing-pending-request-id"}
```

**Output:** `RequestMutationResult`.

| Field | Type | Notes |
|---|---|---|
| `request_id` | `string` | Approved request ID. |
| `status` | `RequestStatus` | `Approved`. |
| `funding_summary` | `FundingSummary \| null` | Updated summary for the request's fund. |
| `payment` | `PaymentRecord \| null` | `null` on approval. |

`FundingSummary` fields:

| Field | Type |
|---|---|
| `fund_id` | `string` |
| `fund_name` | `string` |
| `allocation_usd` | `string` |
| `committed_usd` | `string` |
| `paid_usd` | `string` |
| `available_usd` | `string` |

Example:

```json
{
  "request_id": "existing-pending-request-id",
  "status": "Approved",
  "funding_summary": {
    "fund_id": "cb_emergency_fund",
    "fund_name": "Emergency Assistance Fund",
    "allocation_usd": "10000.00",
    "committed_usd": "300.00",
    "paid_usd": "0.00",
    "available_usd": "9700.00"
  },
  "payment": null
}
```

**Errors:**

- `FORBIDDEN` if the configured identity is not a Program Manager.
- `VALIDATION_ERROR` if `request_id` is blank. A missing required `request_id` is a framework-level argument validation failure, not a guaranteed project `VALIDATION_ERROR`.
- `NOT_FOUND` if the request is not in the configured nonprofit.
- `DUPLICATE_OPERATION` if the request is already `Approved`; the error includes `status: "Approved"`.
- `INVALID_STATE` if the request is not `Pending` (for example, it is `Rejected` or `Paid`).
- `INSUFFICIENT_FUNDS` if the fund does not have enough available balance for the full request amount.
- `INTERNAL_ERROR` for unexpected failures or an internal funding-integrity failure.

### 5. `reject_request`

**Purpose:** Reject a `Pending` request. Rejection does not change funding balances.

**Authorized role:** Program Manager.

**Input:**

| Field | Type | Required | Constraints |
|---|---|---:|---|
| `request_id` | `string` | Yes | Non-empty after trimming; request must belong to the configured nonprofit. |

Example:

```json
{"request_id": "existing-pending-request-id"}
```

**Output:** `RequestMutationResult`.

| Field | Type | Notes |
|---|---|---|
| `request_id` | `string` | Rejected request ID. |
| `status` | `RequestStatus` | `Rejected`. |
| `funding_summary` | `FundingSummary \| null` | `null` on rejection. |
| `payment` | `PaymentRecord \| null` | `null` on rejection. |

Example:

```json
{
  "request_id": "existing-pending-request-id",
  "status": "Rejected",
  "funding_summary": null,
  "payment": null
}
```

**Errors:**

- `FORBIDDEN` if the configured identity is not a Program Manager.
- `VALIDATION_ERROR` if `request_id` is blank. A missing required `request_id` is a framework-level argument validation failure, not a guaranteed project `VALIDATION_ERROR`.
- `NOT_FOUND` if the request is not in the configured nonprofit.
- `INVALID_STATE` if the request is not `Pending`.

### 6. `record_payment`

**Purpose:** Record a simulated payment for the full amount of an `Approved` request and transition it to `Paid`. The payment record and status change are committed in one write transaction.

**Authorized role:** Finance Staff.

**Input:**

| Field | Type | Required | Constraints |
|---|---|---:|---|
| `request_id` | `string` | Yes | Non-empty after trimming; request must belong to the configured nonprofit. |

Example:

```json
{"request_id": "existing-approved-request-id"}
```

**Output:** `RequestMutationResult`.

| Field | Type | Notes |
|---|---|---|
| `request_id` | `string` | Paid request ID. |
| `status` | `RequestStatus` | `Paid`. |
| `funding_summary` | `FundingSummary \| null` | Updated summary for the request's fund. |
| `payment` | `PaymentRecord \| null` | Newly recorded full payment. |

`PaymentRecord` fields:

| Field | Type |
|---|---|
| `payment_id` | `string` |
| `request_id` | `string` |
| `amount_usd` | `string` |
| `recorded_by` | `string` |
| `recorded_at` | `string` |

Example:

```json
{
  "request_id": "existing-approved-request-id",
  "status": "Paid",
  "funding_summary": {
    "fund_id": "cb_emergency_fund",
    "fund_name": "Emergency Assistance Fund",
    "allocation_usd": "10000.00",
    "committed_usd": "0.00",
    "paid_usd": "300.00",
    "available_usd": "9700.00"
  },
  "payment": {
    "payment_id": "generated-payment-id",
    "request_id": "existing-approved-request-id",
    "amount_usd": "300.00",
    "recorded_by": "cb_finance_1",
    "recorded_at": "2026-12-31T10:00:00.000000Z"
  }
}
```

**Errors:**

- `FORBIDDEN` if the configured identity is not Finance Staff.
- `VALIDATION_ERROR` if `request_id` is blank. A missing required `request_id` is a framework-level argument validation failure, not a guaranteed project `VALIDATION_ERROR`.
- `NOT_FOUND` if the request is not in the configured nonprofit.
- `INVALID_STATE` if the request is not `Approved`.
- `DUPLICATE_OPERATION` if the request is already `Paid`; the error includes `status: "Paid"` and the existing `payment` record.
- `INTERNAL_ERROR` if the stored payment/request state is inconsistent or an unexpected failure occurs.

### 7. `get_request`

**Purpose:** Retrieve the details of a request belonging to the configured staff member's nonprofit.

**Authorized roles:** Case Worker, Program Manager, Finance Staff.

**Input:**

| Field | Type | Required | Constraints |
|---|---|---:|---|
| `request_id` | `string` | Yes | Non-empty after trimming. |

Example:

```json
{"request_id": "existing-request-id"}
```

**Output:** `RequestRecord`.

| Field | Type | Notes |
|---|---|---|
| `request_id` | `string` | Request ID. |
| `participant_id` | `string` | Participant ID. |
| `fund_id` | `string` | Fund ID. |
| `purpose` | `string` | Purpose supplied at creation. |
| `amount_usd` | `string` | Fixed two-decimal USD string. |
| `status` | `RequestStatus` | `Pending`, `Approved`, `Rejected` or `Paid`. |
| `created_by` | `string` | Creating staff ID. |
| `created_at` | `string` | UTC timestamp in ISO 8601 form. |
| `approved_by` | `string \| null` | Set when approved; otherwise `null`. |
| `approved_at` | `string \| null` | Set when approved; otherwise `null`. |
| `rejected_by` | `string \| null` | Set when rejected; otherwise `null`. |
| `rejected_at` | `string \| null` | Set when rejected; otherwise `null`. |

Example:

```json
{
  "request_id": "existing-request-id",
  "participant_id": "cb_participant_1",
  "fund_id": "cb_emergency_fund",
  "purpose": "Emergency housing support",
  "amount_usd": "300.00",
  "status": "Approved",
  "created_by": "cb_caseworker_1",
  "created_at": "2026-12-31T09:00:00.000000Z",
  "approved_by": "cb_manager_1",
  "approved_at": "2026-12-31T09:10:00.000000Z",
  "rejected_by": null,
  "rejected_at": null
}
```

**Errors:** `VALIDATION_ERROR` if `request_id` is blank; `NOT_FOUND` if the request is not in the configured nonprofit.

### 8. `get_funding_summary`

**Purpose:** Return funding balances derived from the fund allocation and request statuses.

**Authorized roles:** Case Worker, Program Manager, Finance Staff.

**Input:**

| Field | Type | Required | Constraints |
|---|---|---:|---|
| `fund_id` | `string` | Yes | Non-empty after trimming; fund must belong to the configured nonprofit. |

Example:

```json
{"fund_id": "cb_emergency_fund"}
```

**Output:** `FundingSummary`.

| Field | Type | Meaning |
|---|---|---|
| `fund_id` | `string` | Fund ID. |
| `fund_name` | `string` | Fund name. |
| `allocation_usd` | `string` | Fixed allocation. |
| `committed_usd` | `string` | Sum of `Approved` requests. |
| `paid_usd` | `string` | Sum of `Paid` requests. |
| `available_usd` | `string` | Allocation minus committed and paid amounts. |

Example:

```json
{
  "fund_id": "cb_emergency_fund",
  "fund_name": "Emergency Assistance Fund",
  "allocation_usd": "10000.00",
  "committed_usd": "300.00",
  "paid_usd": "0.00",
  "available_usd": "9700.00"
}
```

**Errors:** `VALIDATION_ERROR` if `fund_id` is blank; a missing required `fund_id` is a framework-level argument validation failure, not a guaranteed project `VALIDATION_ERROR`; `NOT_FOUND` if the fund is not in the configured nonprofit; `INTERNAL_ERROR` if the calculated available balance violates the nonnegative-availability invariant.

## Error code reference

| Code | Meaning | Typical trigger |
|---|---|---|
| `VALIDATION_ERROR` | A business input that reaches service validation failed. | Blank ID/purpose, invalid amount or excess decimal precision. Missing required arguments and malformed argument types may instead be rejected by FastMCP/Pydantic before the tool function runs. |
| `FORBIDDEN` | The configured staff role cannot perform the operation. | A Case Worker calls `approve_request`, or a non-Finance user calls `record_payment`. |
| `NOT_FOUND` | The requested record is unavailable in the caller's nonprofit. | Unknown ID or cross-nonprofit record. |
| `INVALID_STATE` | The requested state transition is not allowed. | Approving/rejecting a non-Pending request or paying a non-Approved request. |
| `INSUFFICIENT_FUNDS` | The fund cannot cover the full request amount. | Approval would exceed available funding. |
| `DUPLICATE_OPERATION` | The operation has already been completed. | Re-approving an Approved request or re-paying a Paid request. |
| `INTERNAL_ERROR` | An unexpected or integrity-related failure occurred. | Unhandled exception or inconsistent payment/funding data. |

## Contract gaps and implementation boundaries

- The tool signatures declare the input schema. FastMCP/Pydantic can reject malformed argument types and missing required arguments before the service wrapper executes; those framework-level errors are not normalized by `_invoke` into the project's business-error JSON envelope. Blank values and invalid amounts that reach service validation produce the project's `VALIDATION_ERROR`.
- `purpose` is checked for non-blank content, but no maximum length is enforced by the current service.
- `create_request` does not accept an idempotency key. Repeating a successful create call can create another request.
- The payment is simulated and stored locally. No external payment provider is called.
- The server uses a trusted fixture identity configured per process. OAuth, user login and production identity provisioning are not implemented here.
- The examples use representative fixture identifiers and illustrative generated IDs/timestamps. Generated request IDs, payment IDs and timestamps vary at runtime.
