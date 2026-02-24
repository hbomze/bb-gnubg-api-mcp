"""API key authentication middleware for HTTP transport."""

from __future__ import annotations

import hmac

from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.middleware import Middleware, MiddlewareContext


class ApiKeyAuth(Middleware):
    """Validates Bearer token from Authorization header against API_KEY."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        self._check_auth()
        return await call_next(context)

    def _check_auth(self) -> None:
        headers = get_http_headers()
        if headers is None:
            # stdio transport — no auth needed
            return

        auth = headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            from fastmcp.exceptions import ToolError

            raise ToolError("Missing or invalid Authorization header. Expected 'Bearer <api_key>'.")

        token = auth[7:]  # strip "Bearer "
        if not hmac.compare_digest(token, self.api_key):
            from fastmcp.exceptions import ToolError

            raise ToolError("Invalid API key.")
