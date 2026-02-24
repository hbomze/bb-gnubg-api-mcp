"""Entry point for running the server: python -m bb_gnubg_mcp"""

from __future__ import annotations

import os
import sys


def main() -> None:
    transport = os.environ.get("MCP_TRANSPORT", "stdio")

    from bb_gnubg_mcp.server import mcp

    if transport == "http":
        api_key = os.environ.get("API_KEY", "")
        if not api_key:
            print("ERROR: API_KEY env var required for HTTP transport", file=sys.stderr)
            raise SystemExit(1)

        # Add auth middleware for HTTP mode
        from bb_gnubg_mcp.auth import ApiKeyAuth

        mcp.add_middleware(ApiKeyAuth(api_key))

        # Add health check route
        from starlette.requests import Request
        from starlette.responses import JSONResponse

        @mcp.custom_route("/health", methods=["GET"])
        async def health(request: Request) -> JSONResponse:
            return JSONResponse({"status": "ok", "version": "0.1.0"})

        port = int(os.environ.get("PORT", "8000"))
        print(f"Starting bb-gnubg-mcp on HTTP port {port}", file=sys.stderr)
        mcp.run(transport="http", host="0.0.0.0", port=port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
