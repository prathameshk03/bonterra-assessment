# Bonterra Emergency Assistance Funding

This is a local, headless emergency assistance funding exercise. Its business rules and acceptance criteria are defined by [`docs/specification.md`](docs/specification.md). SQLite stores requests and simulated payments. Requests are created as Pending, approved requests reserve the full amount, and finance staff record one full payment. Funding summaries derive committed and paid amounts from request state.

[`BONTERRA_SUBMISSION.md`](BONTERRA_SUBMISSION.md) is the concise submission document covering all details.

## Architecture

- `src/bonterra/server.py` starts the FastMCP stdio server and resolves one trusted staff fixture identity for the process.
- `src/bonterra/tools/mcp_tools.py` exposes the MCP schemas and delegates calls to the service layer.
- `src/bonterra/services/` contains participant, fund, request, money and funding operations; `authorization.py` applies role and nonprofit checks.
- `database.py` defines the SQLite schema and connection settings. Normal server startup does not reset, seed or initialize the database.
- `scripts/reset_db.py` creates the schema and repeatably seeds two nonprofits. `scripts/demo_client.py` demonstrates the workflow over MCP stdio.

Money is stored as integer cents. Approval uses a serialized write transaction; payment insertion and the Paid transition share a transaction. This exercise uses local SQLite and simulated payments only.

## Setup and tests

Prerequisite: Python 3.12 (the final verification environment used Python 3.12.10). From the repository root, use PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r requirements.txt
python -m pip check
python -m pytest -q
```

## Database and server

Create or reset the default database and its synthetic fixtures:

```powershell
python scripts/reset_db.py
```

Reset replaces business rows with the predictable fixtures. The default database is `data/bonterra.sqlite3`; `BONTERRA_DB_PATH` or `--db-path` selects another SQLite file. For example:

```powershell
python scripts/reset_db.py --db-path .\data\demo.sqlite3
$env:BONTERRA_DB_PATH = Join-Path (Get-Location) 'data\demo.sqlite3'
```

To start the server, select one seeded identity and expose the `src` layout to Python:

```powershell
$env:BONTERRA_STAFF_ID = 'cb_caseworker_1'
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m bonterra.server
```

The supported identities are:

| Identity | Nonprofit | Role |
| --- | --- | --- |
| `cb_caseworker_1` | Community Bridge | Case Worker |
| `cb_manager_1` | Community Bridge | Program Manager |
| `cb_finance_1` | Community Bridge | Finance Staff |
| `np2_caseworker_1` | Nonprofit Two | Case Worker |
| `np2_manager_1` | Nonprofit Two | Program Manager |
| `np2_finance_1` | Nonprofit Two | Finance Staff |

The server rejects missing, blank or unknown identity configuration. Identity, role and nonprofit are never MCP arguments. Server logs go to stderr; MCP uses stdout for stdio protocol traffic.

## MCP tools

| Tool | Purpose and permission |
| --- | --- |
| `list_participants` | Search the caller's participants; all roles. |
| `list_funds` | Search the caller's funds; all roles. |
| `create_request` | Create a Pending request; Case Worker. |
| `approve_request` | Approve and reserve available funding; Program Manager. |
| `reject_request` | Reject a Pending request; Program Manager. |
| `record_payment` | Record the approved request's full amount once; Finance Staff. |
| `get_request` | Retrieve a scoped request; all roles. |
| `get_funding_summary` | Retrieve allocation, committed, paid and available; all roles. |

Lists are unpaginated for the small fixture data and sorted by case-insensitive name, then ID. See the specification for input, output and error contracts.

## MCP demonstration

The demo uses three separate server processes (Case Worker, Program Manager and Finance Staff) that share one database. It requires an already initialized and seeded database; it never resets or seeds one. Each run creates an additional request and payment.

```powershell
python scripts/reset_db.py
python scripts/demo_client.py
```

For a custom database path, pass the same path to setup and demo:

```powershell
python scripts/reset_db.py --db-path .\data\demo.sqlite3
python scripts/demo_client.py --db-path .\data\demo.sqlite3
```

## Assumptions and limitations

The fixture uses USD, fixed fund allocations and one full simulated payment per approved request. Request details cannot be edited; resubmission requires a new request. There is no real payment integration, cancellation, refund, append-only audit ledger, production OAuth identity, hosted transport, pagination or production deployment. The environment-selected fixture identity is for this exercise, not production authentication. See the specification's assumptions and production approach for deferred business and security decisions.

Traceability and AI-assisted workflow evidence are in [`docs/requirement-test-mapping.md`](docs/requirement-test-mapping.md) and [`docs/AI_WORKFLOW.md`](docs/AI_WORKFLOW.md).
