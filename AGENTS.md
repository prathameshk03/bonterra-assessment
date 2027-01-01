# Project Instructions

## Objective and source of truth

Build the minimal Bonterra Emergency Assistance Funding take-home application: a headless MCP server backed by persistent local SQLite storage. The authoritative requirements are in [`docs/specification.md`](docs/specification.md). Follow that document for business behavior, requirement IDs, data ownership, acceptance criteria, and scope. Do not silently reinterpret or change it. If implementation exposes a material contradiction or missing business decision, document the issue and proposed resolution before changing behavior.

## Technology and scope

- Target Python 3.12, SQLite, Pydantic, a compatible FastMCP/MCP Python SDK, and PyTest.
- Pin dependencies to compatible specific versions in `requirements.txt`; do not add dependencies or features without a concrete need within the assessment scope.
- Keep the application local and headless. Do not add a frontend, real payment integration, OAuth infrastructure, hosted deployment, MCP resources/prompts, or other out-of-scope features.
- Normal server startup must preserve database contents. Schema initialization and synthetic data reset/seed belong to the separate repeatable setup command.

## Architecture conventions

- Keep MCP transport and tool schemas in `tools/` and `server.py`; business rules belong in service functions and must not depend on MCP transport details.
- Keep trusted fixture identity resolution separate from authorization checks. Resolve one identity for a server process using a documented environment variable; reject startup if it is missing or unknown. Never accept caller-controlled role, staff identity, or nonprofit identity through tool arguments.
- Enforce role permissions and nonprofit ownership in the service layer on every operation. Scope lookups by the authenticated staff member's nonprofit so inaccessible records consistently return `NOT_FOUND` without revealing their existence.
- Use per-operation SQLite connections, enable foreign keys on each connection, and configure a bounded busy timeout. Use straightforward foreign keys, uniqueness constraints, and checks. Add composite foreign-key constraints for nonprofit ownership where they materially improve integrity without needless schema complexity.
- Use deterministic ordering for list results, document that behavior, and keep fixture results unpaginated for the small synthetic dataset.
- Keep changes small and readable. Avoid unnecessary repositories, generic frameworks, abstractions, and dependencies.

## Financial correctness

- Store money as integer USD cents. Never use binary floating-point arithmetic for financial calculations.
- Validate positive monetary inputs with no more than two decimal places before converting to cents; never silently round invalid input.
- Treat request status and amount as the source for committed and paid aggregates. Do not add independently mutable committed or paid counters to funds.
- Calculate `available = allocation - committed - paid`; available, committed, and paid must never be negative.
- Request creation and rejection do not change balances. Approval commits the full amount once. Payment moves the full amount from committed to paid, leaving available unchanged.
- Serialize approval with `BEGIN IMMEDIATE`; calculate available funding inside the transaction. Insert a payment and change its request to `Paid` in the same transaction. Enforce at most one payment per request in the database.
- Invalid, unauthorized, insufficient-funds, or failed operations must not partially change business state.

## MCP requirements

- Expose the eight tools named in the specification with explicit validated inputs, structured outputs, and useful descriptions of constraints.
- Use consistent mutation result schemas and the specified error codes. Do not leak internal details or cross-nonprofit records. A safe duplicate-payment response should identify the existing payment and its amount/status where possible.
- Support local stdio transport and keep application logs off MCP protocol output.
- The MCP end-to-end demonstration must use three distinct trusted identities: Case Worker, Program Manager, and Finance Staff. Launch separate server processes with different trusted environment configurations; all processes connect to the same persistent SQLite database. Identity must never be switchable through tool arguments.

## Testing and verification

- Map requirements to implementation and tests. Cover financial arithmetic, state transitions, authorization, nonprofit isolation, persistence, and structured MCP behavior.
- Test approval concurrency meaningfully: use a file-backed SQLite test database, independent connections, concurrent threads or processes, and synchronization that creates overlapping approval attempts. With $500 available and two concurrent Pending requests for $400 each, exactly one approval succeeds, the other remains Pending, committed is $400, and available is $100. Sequential calls are not proof of concurrency safety.
- Include an automated MCP client/server end-to-end test and a reproducible demonstration using all three role identities.
- Report only checks actually run, including failures and checks not run. Do not describe an unexecuted check as passed.

## Coding and AI-assisted change review

- Use clear names, type annotations where useful, narrow functions, and explicit transaction boundaries. Keep comments focused on non-obvious invariants or decisions.
- Review AI-generated changes against the specification and relevant requirement IDs. Independently inspect authorization boundaries, SQL constraints, transaction and rollback behavior, and test evidence. Correctness and security review remain the engineer's responsibility.
- Do not delegate overlapping edits to shared files without coordination. Do not manufacture AI workflow mistakes or verification evidence.
- Keep the submission within the stated three-hour active-work limit. Prioritize required behavior and verification over polish or feature expansion.
