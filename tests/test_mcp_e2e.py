"""Process-level MCP tests using the pinned Python client over stdio."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from bonterra.database import connect


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
TOOL_NAMES = {
    "list_participants",
    "list_funds",
    "create_request",
    "approve_request",
    "reject_request",
    "record_payment",
    "get_request",
    "get_funding_summary",
}


def _server_env(database_path: Path, staff_id: str | None) -> dict[str, str]:
    env = os.environ.copy()
    env["BONTERRA_DB_PATH"] = str(database_path)
    if staff_id is None:
        env.pop("BONTERRA_STAFF_ID", None)
    else:
        env["BONTERRA_STAFF_ID"] = staff_id
    current_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        str(SOURCE_ROOT)
        if not current_pythonpath
        else str(SOURCE_ROOT) + os.pathsep + current_pythonpath
    )
    return env


def _transport(database_path: Path, staff_id: str) -> StdioTransport:
    return StdioTransport(
        command=sys.executable,
        args=["-m", "bonterra.server"],
        env=_server_env(database_path, staff_id),
        cwd=str(PROJECT_ROOT),
        keep_alive=False,
    )


def _payload(result) -> dict:
    if result.structured_content is not None:
        return result.structured_content
    text_blocks = [block.text for block in result.content if hasattr(block, "text")]
    if result.is_error:
        return json.loads("\n".join(text_blocks))
    raise AssertionError(f"MCP result did not contain structured output: {result!r}")


def _framework_error_text(result) -> str:
    assert result.is_error is True
    assert result.structured_content is None
    text_blocks = [block.text for block in result.content if hasattr(block, "text")]
    assert text_blocks
    text = "\n".join(text_blocks)
    try:
        json.loads(text)
    except json.JSONDecodeError:
        return text
    raise AssertionError("Framework validation error unexpectedly used JSON content")


def _request_count(database_path: Path) -> int:
    connection = connect(database_path)
    try:
        return connection.execute("SELECT COUNT(*) FROM request").fetchone()[0]
    finally:
        connection.close()


def test_stdio_mcp_three_identity_workflow(seeded_database: Path) -> None:
    async def scenario() -> None:
        async with Client(_transport(seeded_database, "cb_caseworker_1"), timeout=15) as worker:
            tools = await worker.list_tools()
            assert {tool.name for tool in tools} == TOOL_NAMES
            schemas = {tool.name: tool.inputSchema for tool in tools}
            output_schemas = {tool.name: tool.outputSchema for tool in tools}
            assert all(schema is not None for schema in output_schemas.values())
            expected_inputs = {
                "list_participants": ({"search"}, set()),
                "list_funds": ({"search"}, set()),
                "create_request": (
                    {"participant_id", "fund_id", "purpose", "amount"},
                    {"participant_id", "fund_id", "purpose", "amount"},
                ),
                "approve_request": ({"request_id"}, {"request_id"}),
                "reject_request": ({"request_id"}, {"request_id"}),
                "record_payment": ({"request_id"}, {"request_id"}),
                "get_request": ({"request_id"}, {"request_id"}),
                "get_funding_summary": ({"fund_id"}, {"fund_id"}),
            }
            for name, (properties, required) in expected_inputs.items():
                schema = schemas[name]
                assert set(schema["properties"]) == properties
                assert set(schema.get("required", [])) == required
                forbidden_fields = {"staff_id", "identity", "role", "nonprofit_id"}
                assert not (forbidden_fields & set(schema["properties"]))

            for name in (
                "create_request",
                "approve_request",
                "reject_request",
                "record_payment",
            ):
                mutation_properties = output_schemas[name]["properties"]
                assert {"request_id", "status", "payment"} <= set(
                    mutation_properties
                )

            mutation_properties = output_schemas["record_payment"]["properties"]
            payment_schema = mutation_properties["payment"]
            payment_properties = next(
                option["properties"]
                for option in payment_schema["anyOf"]
                if "properties" in option
            )
            assert {"payment_id", "request_id", "amount_usd"} <= set(
                payment_properties
            )

            request_properties = output_schemas["get_request"]["properties"]
            assert {
                "request_id",
                "participant_id",
                "fund_id",
                "purpose",
                "amount_usd",
                "status",
            } <= set(request_properties)

            summary_properties = output_schemas["get_funding_summary"]["properties"]
            assert {
                "allocation_usd",
                "committed_usd",
                "paid_usd",
                "available_usd",
            } <= set(summary_properties)

            before_result = await worker.call_tool(
                "get_funding_summary", {"fund_id": "cb_emergency_fund"}
            )
            before = _payload(before_result)
            created_result = await worker.call_tool(
                "create_request",
                {
                    "participant_id": "cb_participant_1",
                    "fund_id": "cb_emergency_fund",
                    "purpose": "Emergency housing support",
                    "amount": "300.00",
                },
            )
            created = _payload(created_result)
            request_id = created["request_id"]

            forbidden = await worker.call_tool(
                "approve_request", {"request_id": request_id}, raise_on_error=False
            )
            assert forbidden.is_error is True
            assert _payload(forbidden)["code"] == "FORBIDDEN"

        async with Client(
            _transport(seeded_database, "cb_manager_1"), timeout=15
        ) as manager:
            approved = _payload(
                await manager.call_tool("approve_request", {"request_id": request_id})
            )
            assert approved["status"] == "Approved"

        async with Client(
            _transport(seeded_database, "cb_finance_1"), timeout=15
        ) as finance:
            paid = _payload(
                await finance.call_tool("record_payment", {"request_id": request_id})
            )
            assert paid["status"] == "Paid"
            assert paid["payment"]["request_id"] == request_id
            assert paid["payment"]["amount_usd"] == "300.00"

            duplicate = await finance.call_tool(
                "record_payment", {"request_id": request_id}, raise_on_error=False
            )
            duplicate_payload = _payload(duplicate)
            assert duplicate.is_error is True
            assert duplicate_payload["code"] == "DUPLICATE_OPERATION"
            assert (
                duplicate_payload["payment"]["payment_id"]
                == paid["payment"]["payment_id"]
            )

            final_request = _payload(
                await finance.call_tool("get_request", {"request_id": request_id})
            )
            after = _payload(
                await finance.call_tool(
                    "get_funding_summary", {"fund_id": "cb_emergency_fund"}
                )
            )
            assert final_request["status"] == "Paid"
            assert after["allocation_usd"] == before["allocation_usd"]
            assert int(after["paid_usd"].replace(".", "")) == int(
                before["paid_usd"].replace(".", "")
            ) + 30_000
            assert after["committed_usd"] == before["committed_usd"]
            assert int(after["available_usd"].replace(".", "")) == int(
                before["available_usd"].replace(".", "")
            ) - 30_000

    asyncio.run(scenario())


def test_stdio_server_rejects_missing_and_unknown_identity(seeded_database: Path) -> None:
    for staff_id in (None, "", "unknown_fixture_identity"):
        completed = subprocess.run(
            [sys.executable, "-m", "bonterra.server"],
            cwd=PROJECT_ROOT,
            env=_server_env(seeded_database, staff_id),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert completed.returncode == 2
        assert "identity configuration failed" in completed.stderr.lower()
        assert completed.stdout == ""


def test_stdio_server_reports_database_startup_failure(seeded_database: Path) -> None:
    blocker = seeded_database.parent / "database-parent-is-a-file"
    blocker.write_text("not a directory", encoding="utf-8")
    invalid_database_path = blocker / "bonterra.sqlite3"
    completed = subprocess.run(
        [sys.executable, "-m", "bonterra.server"],
        cwd=PROJECT_ROOT,
        env=_server_env(invalid_database_path, "cb_caseworker_1"),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert completed.returncode == 2
    assert "database startup failed" in completed.stderr.lower()
    assert completed.stdout == ""


def test_stdio_maps_business_errors_to_codes(seeded_database: Path) -> None:
    async def scenario() -> None:
        async with Client(
            _transport(seeded_database, "cb_caseworker_1"), timeout=15
        ) as worker:
            missing = await worker.call_tool(
                "get_request", {"request_id": "not-a-request"}, raise_on_error=False
            )
            assert missing.is_error is True
            assert _payload(missing)["code"] == "NOT_FOUND"

            invalid_amount = await worker.call_tool(
                "create_request",
                {
                    "participant_id": "cb_participant_1",
                    "fund_id": "cb_emergency_fund",
                    "purpose": "Over precision validation check",
                    "amount": "1.001",
                },
                raise_on_error=False,
            )
            assert invalid_amount.is_error is True
            assert _payload(invalid_amount)["code"] == "VALIDATION_ERROR"

            created = _payload(
                await worker.call_tool(
                    "create_request",
                    {
                        "participant_id": "cb_participant_1",
                        "fund_id": "cb_emergency_fund",
                        "purpose": "Insufficient funding and invalid state check",
                        "amount": "10000.01",
                    },
                )
            )
            request_id = created["request_id"]

        async with Client(
            _transport(seeded_database, "cb_manager_1"), timeout=15
        ) as manager:
            insufficient = await manager.call_tool(
                "approve_request", {"request_id": request_id}, raise_on_error=False
            )
            assert insufficient.is_error is True
            assert _payload(insufficient)["code"] == "INSUFFICIENT_FUNDS"

        async with Client(
            _transport(seeded_database, "cb_finance_1"), timeout=15
        ) as finance:
            invalid_state = await finance.call_tool(
                "record_payment", {"request_id": request_id}, raise_on_error=False
            )
            assert invalid_state.is_error is True
            assert _payload(invalid_state)["code"] == "INVALID_STATE"

    asyncio.run(scenario())


def test_stdio_distinguishes_framework_validation_from_application_errors(
    seeded_database: Path,
) -> None:
    async def scenario() -> None:
        async with Client(
            _transport(seeded_database, "cb_caseworker_1"), timeout=15
        ) as worker:
            before = _payload(
                await worker.call_tool(
                    "get_funding_summary", {"fund_id": "cb_emergency_fund"}
                )
            )

            missing_purpose = await worker.call_tool(
                "create_request",
                {
                    "participant_id": "cb_participant_1",
                    "fund_id": "cb_emergency_fund",
                    "amount": "1.00",
                },
                raise_on_error=False,
            )
            missing_text = _framework_error_text(missing_purpose).lower()
            assert "purpose" in missing_text
            assert "missing required argument" in missing_text

            wrong_participant_type = await worker.call_tool(
                "create_request",
                {
                    "participant_id": 17,
                    "fund_id": "cb_emergency_fund",
                    "purpose": "Validation test",
                    "amount": "1.00",
                },
                raise_on_error=False,
            )
            wrong_type_text = _framework_error_text(wrong_participant_type).lower()
            assert "participant_id" in wrong_type_text
            assert "valid string" in wrong_type_text
            assert _request_count(seeded_database) == 0
            after_framework_errors = _payload(
                await worker.call_tool(
                    "get_funding_summary", {"fund_id": "cb_emergency_fund"}
                )
            )
            assert after_framework_errors == before

            for label, purpose, amount, expected_message in (
                ("blank purpose", "   ", "1.00", "Purpose is required"),
                (
                    "zero amount",
                    "Validation test",
                    "0.00",
                    "Amount must be a positive finite value",
                ),
                (
                    "negative amount",
                    "Validation test",
                    "-1.00",
                    "Amount must be a positive finite value",
                ),
                (
                    "excess precision",
                    "Validation test",
                    "1.001",
                    "Amount must have no more than two decimal places",
                ),
            ):
                result = await worker.call_tool(
                    "create_request",
                    {
                        "participant_id": "cb_participant_1",
                        "fund_id": "cb_emergency_fund",
                        "purpose": purpose,
                        "amount": amount,
                    },
                    raise_on_error=False,
                )
                payload = _payload(result)
                assert result.is_error is True, label
                assert payload["code"] == "VALIDATION_ERROR", label
                assert expected_message in payload["message"], label

            invalid_id = await worker.call_tool(
                "get_request",
                {"request_id": "no-such-request"},
                raise_on_error=False,
            )
            invalid_id_payload = _payload(invalid_id)
            assert invalid_id.is_error is True
            assert invalid_id_payload["code"] == "NOT_FOUND"
            assert invalid_id_payload["message"] == "Request not found"

            oversized = _payload(
                await worker.call_tool(
                    "create_request",
                    {
                        "participant_id": "cb_participant_1",
                        "fund_id": "cb_emergency_fund",
                        "purpose": "Insufficient funds test",
                        "amount": "10000.01",
                    },
                )
            )
            forbidden = await worker.call_tool(
                "approve_request",
                {"request_id": oversized["request_id"]},
                raise_on_error=False,
            )
            forbidden_payload = _payload(forbidden)
            assert forbidden.is_error is True
            assert forbidden_payload["code"] == "FORBIDDEN"

            after_worker_errors = _payload(
                await worker.call_tool(
                    "get_funding_summary", {"fund_id": "cb_emergency_fund"}
                )
            )
            pending = _payload(
                await worker.call_tool(
                    "get_request", {"request_id": oversized["request_id"]}
                )
            )
            assert pending["status"] == "Pending"
            assert after_worker_errors == before

        async with Client(
            _transport(seeded_database, "cb_manager_1"), timeout=15
        ) as manager:
            insufficient = await manager.call_tool(
                "approve_request",
                {"request_id": oversized["request_id"]},
                raise_on_error=False,
            )
            insufficient_payload = _payload(insufficient)
            assert insufficient.is_error is True
            assert insufficient_payload["code"] == "INSUFFICIENT_FUNDS"
            assert "insufficient available funding" in insufficient_payload["message"]
            pending_after = _payload(
                await manager.call_tool(
                    "get_request", {"request_id": oversized["request_id"]}
                )
            )
            summary_after = _payload(
                await manager.call_tool(
                    "get_funding_summary", {"fund_id": "cb_emergency_fund"}
                )
            )
            assert pending_after["status"] == "Pending"
            assert summary_after == before

        assert _request_count(seeded_database) == 1

    asyncio.run(scenario())


def test_stdio_cross_nonprofit_request_access_returns_not_found(
    seeded_database: Path,
) -> None:
    async def scenario() -> None:
        async with Client(
            _transport(seeded_database, "np2_caseworker_1"), timeout=15
        ) as other_worker:
            other_before = _payload(
                await other_worker.call_tool(
                    "get_funding_summary", {"fund_id": "np2_emergency_fund"}
                )
            )
            created = _payload(
                await other_worker.call_tool(
                    "create_request",
                    {
                        "participant_id": "np2_participant_1",
                        "fund_id": "np2_emergency_fund",
                        "purpose": "Cross-tenant validation test",
                        "amount": "10.00",
                    },
                )
            )

        async with Client(
            _transport(seeded_database, "cb_caseworker_1"), timeout=15
        ) as worker:
            result = await worker.call_tool(
                "get_request",
                {"request_id": created["request_id"]},
                raise_on_error=False,
            )
            payload = _payload(result)
            assert result.is_error is True
            assert payload["code"] == "NOT_FOUND"
            assert payload["message"] == "Request not found"

        async with Client(
            _transport(seeded_database, "np2_caseworker_1"), timeout=15
        ) as other_worker:
            still_pending = _payload(
                await other_worker.call_tool(
                    "get_request", {"request_id": created["request_id"]}
                )
            )
            other_after = _payload(
                await other_worker.call_tool(
                    "get_funding_summary", {"fund_id": "np2_emergency_fund"}
                )
            )
            assert still_pending["status"] == "Pending"
            assert other_after == other_before

    asyncio.run(scenario())

