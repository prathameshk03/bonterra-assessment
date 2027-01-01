"""Run the funding workflow through three separate MCP stdio processes."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"


def _database_path(argument: str | None) -> Path:
    if argument:
        return Path(argument).expanduser().resolve()
    configured = os.environ.get("BONTERRA_DB_PATH")
    if configured:
        return Path(configured).expanduser().resolve()
    return PROJECT_ROOT / "data" / "bonterra.sqlite3"


def _transport(database_path: Path, staff_id: str) -> StdioTransport:
    env = os.environ.copy()
    env["BONTERRA_DB_PATH"] = str(database_path)
    env["BONTERRA_STAFF_ID"] = staff_id
    old_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        str(SOURCE_ROOT)
        if not old_pythonpath
        else str(SOURCE_ROOT) + os.pathsep + old_pythonpath
    )
    return StdioTransport(
        command=sys.executable,
        args=["-m", "bonterra.server"],
        env=env,
        cwd=str(PROJECT_ROOT),
        keep_alive=False,
    )


def _result_payload(result) -> dict:
    if result.is_error:
        message = "\n".join(
            block.text for block in result.content if hasattr(block, "text")
        )
        try:
            payload = json.loads(message)
        except json.JSONDecodeError:
            raise RuntimeError(f"MCP tool failed: {message}") from None
        raise RuntimeError(f"Business operation failed: {payload}")
    if result.structured_content is None:
        raise RuntimeError("MCP tool response did not include structured output")
    return result.structured_content


async def _workflow(database_path: Path) -> dict[str, object]:
    async with Client(
        _transport(database_path, "cb_caseworker_1"), timeout=20
    ) as worker:
        tools = await worker.list_tools()
        names = sorted(tool.name for tool in tools)
        created = _result_payload(
            await worker.call_tool(
                "create_request",
                {
                    "participant_id": "cb_participant_1",
                    "fund_id": "cb_emergency_fund",
                    "purpose": "Emergency assistance demonstration",
                    "amount": "300.00",
                },
            )
        )

    request_id = created["request_id"]
    async with Client(
        _transport(database_path, "cb_manager_1"), timeout=20
    ) as manager:
        approved = _result_payload(
            await manager.call_tool("approve_request", {"request_id": request_id})
        )

    async with Client(
        _transport(database_path, "cb_finance_1"), timeout=20
    ) as finance:
        paid = _result_payload(
            await finance.call_tool("record_payment", {"request_id": request_id})
        )
        request = _result_payload(
            await finance.call_tool("get_request", {"request_id": request_id})
        )
        summary = _result_payload(
            await finance.call_tool(
                "get_funding_summary", {"fund_id": "cb_emergency_fund"}
            )
        )

    return {
        "discovered_tools": names,
        "request_id": request_id,
        "approved_status": approved["status"],
        "paid_status": paid["status"],
        "payment": paid["payment"],
        "final_request": request,
        "funding_summary": summary,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run the create, approve, pay, and retrieve workflow through MCP. "
            "The database must already be initialized and seeded. This demo "
            "never resets or seeds it; each run creates an additional request "
            "and payment."
        ),
        epilog=(
            "Prepare the default database with: python scripts/reset_db.py\n"
            "For a custom database, pass --db-path to both reset_db.py and "
            "this demo."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--db-path",
        help="existing seeded database path (defaults to BONTERRA_DB_PATH or data/bonterra.sqlite3)",
    )
    args = parser.parse_args()
    try:
        result = asyncio.run(_workflow(_database_path(args.db_path)))
    except Exception as error:
        print(f"Demo failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
