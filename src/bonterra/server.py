"""Local stdio entry point for the Bonterra funding MCP server."""

from __future__ import annotations

import logging
import sqlite3
import sys
from pathlib import Path

from fastmcp import FastMCP

from bonterra.config import get_database_path
from bonterra.identity import IdentityConfigurationError, resolve_identity
from bonterra.models.schemas import StaffIdentity
from bonterra.tools.mcp_tools import register_tools


def create_server(
    identity: StaffIdentity,
    database_path: str | Path,
) -> FastMCP:
    """Create an MCP server whose tools capture the supplied trusted identity."""
    server = FastMCP("Bonterra Emergency Assistance Funding")
    register_tools(server, identity, database_path)
    return server


def main() -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    database_path = get_database_path()
    try:
        # Resolve exactly once before the MCP transport starts accepting requests.
        identity = resolve_identity(database_path)
    except IdentityConfigurationError as error:
        logging.getLogger(__name__).error(
            "Server identity configuration failed: %s", error
        )
        return 2
    except (OSError, sqlite3.Error) as error:
        logging.getLogger(__name__).error("Database startup failed: %s", error)
        return 2

    create_server(identity, database_path).run(transport="stdio", show_banner=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
