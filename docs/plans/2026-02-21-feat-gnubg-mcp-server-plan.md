---
title: "feat: GNUBG Neural Network MCP Server"
type: feat
date: 2026-02-21
---

# feat: GNUBG Neural Network MCP Server

## Overview

Build an MCP server that exposes all functions from the `gnubg-nn-pypi` Python package as MCP tools. The server wraps GNU Backgammon's neural network evaluation engine — position analysis, move finding, rollouts, board conversions, and bearoff utilities — making them available to LLM agents via the Model Context Protocol.

The server accepts multiple board input formats (JSON boardState matching bb-plays-mcp, Position ID strings, raw 2x25 arrays), is stateless per-call, and runs both locally via stdio and remotely on render.com via streamable-http with API key auth.

## Problem Statement

LLM agents in the BetterBackgammon ecosystem need direct access to GNU Backgammon's neural network engine for position evaluation, move analysis, and rollouts. The existing `bb-plays-mcp` server provides basic move scoring but does not expose the full gnubg API surface (bearoff analysis, cubeful rollouts, position classification, match equity, etc.).

## Proposed Solution

A FastMCP-based Python server (`bb-gnubg-mcp`) with:
- All ~20 gnubg API functions as MCP tools
- Multi-format board input with internal normalization
- Stateless per-call configuration (score, cube, seed as optional params)
- Dual transport: stdio (local) and streamable-http (render.com)
- API key auth for HTTP mode
- Docker packaging for render.com deployment

## Technical Approach

### Architecture

```
                     ┌─────────────────────────────────┐
                     │         FastMCP Server           │
                     │                                  │
  boardState JSON ──►│  resolve_board()  ──► 2x25 arr  │
  Position ID ──────►│  (board.py)                      │
  Raw 2x25 ─────────►│                                  │
                     │  ┌──────────────────────────┐   │
                     │  │   Tool Definitions        │   │
                     │  │   (server.py)             │   │
                     │  │                           │   │
                     │  │  @mcp.tool best_move()    │   │
                     │  │  @mcp.tool probabilities()│──►│──► gnubg C extension
                     │  │  @mcp.tool rollout()      │   │
                     │  │  @mcp.tool moves()        │   │
                     │  │  ... (20 tools)           │   │
                     │  └──────────────────────────┘   │
                     │                                  │
                     │  Auth middleware (HTTP only)      │
                     │  Threading lock (set.* calls)    │
                     └─────────────────────────────────┘
                          │                    │
                       stdio              streamable-http
                     (local)             (render.com:10000)
```

### Project Structure

```
bb-gnubg-mcp/
├── src/bb_gnubg_mcp/
│   ├── __init__.py          # Package init, version
│   ├── __main__.py          # Entry point: python -m bb_gnubg_mcp
│   ├── server.py            # FastMCP server instance + tool definitions
│   └── board.py             # resolve_board() + format conversion helpers
├── tests/
│   ├── test_board.py        # Board conversion unit tests
│   └── test_server.py       # Tool integration tests
├── Dockerfile               # Multi-stage build with uv
├── .dockerignore
├── render.yaml              # render.com Blueprint
├── pyproject.toml           # Package config + dependencies
└── README.md
```

### Implementation Phases

#### Phase 1: Board Conversion Layer (`board.py`)

The foundation. Every tool depends on `resolve_board()` correctly translating input formats to gnubg's 2x25 array.

**Tasks:**

- [x] **1.1** Create `src/bb_gnubg_mcp/__init__.py` with version string
- [x] **1.2** Create `src/bb_gnubg_mcp/board.py` with `resolve_board()` function
- [x] **1.3** Create `tests/test_board.py` with conversion tests

**`resolve_board()` specification:**

Accepts one of three formats and returns a 2x25 nested list:

**Format 1: JSON boardState** (dict with `board.x` and `board.o`)
```python
{
    "board": {
        "x": {"6": 5, "8": 3, "13": 5, "24": 2},  # player-perspective points
        "o": {"6": 5, "8": 3, "13": 5, "24": 2}
    }
}
```

**Format 2: Position ID** (14-char string like `"4HPwATDgc/ABMA"`)
- Call `gnubg.board_from_position_id(pos_id)` directly

**Format 3: Raw 2x25 array** (nested list of 2 × 25 ints)
- Validate structure: exactly 2 lists of exactly 25 non-negative integers
- Pass through directly

**Point number mapping (boardState → 2x25):**

The gnubg 2x25 format uses `board[0]` for player 0 (X) and `board[1]` for player 1 (O). Index 0 = bar, indices 1-24 = board points.

To determine the exact mapping, Phase 1 must start with a mapping test:
1. Call `gnubg.board_from_position_id("4HPwATDgc/ABMA")` (standard starting position)
2. Print the full 2x25 array to see which indices hold the known checker counts
3. The starting position is `{24: 2, 13: 5, 8: 3, 6: 5}` for both players in player-perspective numbering
4. Use this to derive the mapping formula

The existing bb-plays-mcp ecosystem uses player-perspective numbering where both players use 24 as their farthest point and 1 as their ace-point. The `resolve_board()` function must implement the exact same convention.

**Bar and off checkers:**
- Accept `"bar"` as a key in the boardState dict (maps to index 0 in the 2x25 array)
- Borne-off checkers are implicit: `15 - sum(on_board + on_bar)` = number borne off
- Silently ignore unknown fields (e.g., `"score-moves"`, `"max-moves"` from bb-plays-mcp)

**Validation:**
- Point keys must be integers 1-24 or `"bar"` (string keys converted to int)
- Checker counts must be non-negative integers
- Total checkers per player must be ≤ 15
- Reject clearly invalid input before passing to C extension (prevent segfaults)

**Success criteria:**
- `resolve_board({"board": {"x": {"24": 2, "13": 5, "8": 3, "6": 5}, "o": {"24": 2, "13": 5, "8": 3, "6": 5}}})` produces identical output to `gnubg.board_from_position_id("4HPwATDgc/ABMA")`
- Round-trip: boardState → 2x25 → position_id matches direct position_id from the same board

#### Phase 2: Server Skeleton + Core Tools (`server.py`, `__main__.py`)

Stand up the FastMCP server with transport switching, auth, and the most-used tools.

**Tasks:**

- [x] **2.1** Create `src/bb_gnubg_mcp/server.py` — FastMCP instance with server name, version, instructions
- [x] **2.2** Create `src/bb_gnubg_mcp/__main__.py` — entry point with `--transport` / `MCP_TRANSPORT` env var
- [x] **2.3** Add API key auth middleware (HTTP mode only)
- [x] **2.4** Add threading lock for `gnubg.set.*` calls
- [x] **2.5** Implement core tools: `best_move`, `probabilities`, `moves`, `classify`
- [x] **2.6** Implement board conversion tools: `board_from_position_id`, `board_from_position_key`, `position_id`, `key_of_board`
- [x] **2.7** Update `pyproject.toml` with dependencies and entry points

**Server setup (`server.py`):**

```python
from fastmcp import FastMCP

mcp = FastMCP(
    name="bb-gnubg-mcp",
    version="0.1.0",
    instructions="GNU Backgammon neural network evaluation server. "
                 "Accepts board positions as JSON boardState, Position ID strings, "
                 "or raw 2x25 arrays.",
    mask_error_details=True,
)
```

**Entry point (`__main__.py`):**

```python
import os
from bb_gnubg_mcp.server import mcp

def main():
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    if transport == "http":
        api_key = os.environ.get("API_KEY")
        if not api_key:
            raise SystemExit("API_KEY env var required for HTTP transport")
        mcp.run(
            transport="http",
            host="0.0.0.0",
            port=int(os.environ.get("PORT", "8000")),
        )
    else:
        mcp.run()  # stdio

if __name__ == "__main__":
    main()
```

**Auth middleware:**

Use FastMCP's middleware system. Check `Authorization: Bearer <key>` against `API_KEY` env var. Skip for stdio (where `get_http_headers()` returns `None`). If `API_KEY` is not set in HTTP mode, refuse to start.

**Threading lock for `gnubg.set.*`:**

The gnubg C extension uses global state for `set.score()`, `set.cube()`, `set.seed()`. Concurrent HTTP requests could interleave these calls. Solution: a global `asyncio.Lock` wrapping each set+evaluate sequence.

```python
import asyncio
_gnubg_lock = asyncio.Lock()

@mcp.tool
async def best_move(board_input, dice, player, ply=0, score=None, cube=None, seed=None):
    board = resolve_board(board_input)
    async with _gnubg_lock:
        _apply_config(score=score, cube=cube, seed=seed)
        result = gnubg.best_move(board, dice[0], dice[1], n=ply, s=player.upper().encode(), b=True, r=True, list=True)
    return _format_best_move(result)
```

**`_apply_config()` helper:**

Resets state to defaults, then applies any provided overrides:
```python
def _apply_config(score=None, cube=None, seed=None):
    # Always reset to money-game defaults
    gnubg.set.score(0, 0)
    gnubg.set.cube('C', 1, True)  # centered, value 1
    # Apply overrides
    if score:
        gnubg.set.score(score[0], score[1])
    if cube:
        gnubg.set.cube(cube.get("owner", "C"), cube.get("value", 1), cube.get("centered", True))
    if seed is not None:
        gnubg.set.seed(seed)
```

**Tool parameter design — board input:**

Every tool that needs a board accepts these parameters:
- `board_input`: The board in any of the 3 formats (JSON boardState dict, Position ID string, or raw 2x25 list). Use `dict | str | list` union type.
- `player`: Which side is on roll (`"x"` or `"o"`). Required for analysis tools. Not needed for pure conversion tools.
- `dice`: `list[int]` of 2 values. Required for move/best_move tools.
- `score`, `cube`, `seed`: Optional per-call config.

**Tool response format — always labeled dicts:**

Every tool returns a dict with named fields, never raw tuples.

`best_move` returns:
```json
{
    "best_move": [{"from": 13, "to": 7}, {"from": 8, "to": 5}],
    "best_move_notation": "13/7, 8/5",
    "board_after": "...(position ID)...",
    "resign": 0,
    "alternatives": [
        {
            "position_id": "...",
            "moves": "13/7, 6/3",
            "probabilities": {"win": 0.52, "win_gammon": 0.14, "win_bg": 0.01, "lose_gammon": 0.12, "lose_bg": 0.02},
            "equity": -0.031
        }
    ]
}
```

`probabilities` returns:
```json
{
    "win": 0.637,
    "win_gammon": 0.182,
    "win_backgammon": 0.042,
    "lose_gammon": 0.103,
    "lose_backgammon": 0.036
}
```

`classify` returns:
```json
{
    "classification": "contact",
    "code": 3
}
```
(Maps integer constants to human-readable names.)

**Ply/evaluation mode parameter:**

The `probabilities` tool accepts `evaluation_mode` as a string enum:
- `"prune"` → `gnubg.p_prune`
- `"race"` → `gnubg.p_race`
- `"osr"` → `gnubg.p_osr`
- `"bearoff"` → `gnubg.p_bearoff`
- `"0plus1"` → `gnubg.p_0plus1`
- `"1sbear"` → `gnubg.p_1sbear`
- `"1srace"` → `gnubg.p_1srace`

Mapped internally via a dict. The LLM agent never needs to know the integer values.

**`moves` tool output — human-readable notation:**

```json
{
    "legal_moves": [
        {
            "notation": "13/10, 8/5",
            "steps": [{"from": 13, "to": 10}, {"from": 8, "to": 5}],
            "position_key": "X1uASbDgc/ABMA:MAAAABAAIAAA"
        },
        ...
    ]
}
```

Point numbers in notation use player-perspective numbering matching the boardState input format.

**`pyproject.toml` updates:**

```toml
[project]
name = "bb-gnubg-mcp"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = [
    "fastmcp>=2.0",
    "gnubg>=1.1.0a1",
]

[project.scripts]
bb-gnubg-mcp = "bb_gnubg_mcp.__main__:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/bb_gnubg_mcp"]
```

#### Phase 3: Remaining Tools

Implement the rest of the API surface.

**Tasks:**

- [x] **3.1** Simulation tools: `rollout`, `cubeful_rollout`
- [x] **3.2** Bearoff tools: `bearoff_id_2_pos`, `bearoff_probabilities`, `one_checker_race`
- [x] **3.3** Utility tools: `roll`, `equities_value`, `pub_eval_score`, `pub_best_move`
- [x] **3.4** Constants tool: `get_constants`

**`rollout` response:**
```json
{
    "win": 0.44,
    "win_gammon": 0.21,
    "win_backgammon": 0.01,
    "lose_gammon": 0.31,
    "lose_backgammon": 0.03,
    "std_dev": {
        "win": 0.03, "win_gammon": 0.02, "win_backgammon": 0.01,
        "lose_gammon": 0.02, "lose_backgammon": 0.01
    }
}
```
Always request `std=True` and include standard deviations.

**`cubeful_rollout` response:**
```json
{
    "win": 0.49,
    "win_gammon": 0.21,
    "win_backgammon": 0.02,
    "lose": 0.51,
    "lose_gammon": 0.18,
    "lose_backgammon": 0.01,
    "equity": -0.081,
    "equity_cubeful": -0.079,
    "std_error": 0.0031,
    "confidence_interval": "...",
    "cube_decisions": "...",
    "take_point": "...",
    "gammon_value": 0.26
}
```

**Rollout limits:**
- Cap `ngames` at 10,000 (configurable via `MAX_ROLLOUT_GAMES` env var)
- Add `timeout=120.0` on rollout tools to prevent indefinite blocking

**Constants tool:**
Expose as a single `get_constants` tool that returns all constant groups:
```json
{
    "position_classes": {
        "bearoff": 0, "race": 1, "crashed": 2, "contact": 3, "over": 4
    },
    "evaluation_modes": {
        "osr": "...", "bearoff": "...", "prune": "...", "1sbear": "...",
        "race": "...", "0plus1": "...", "1srace": "..."
    },
    "rollout_types": {
        "auto": "...", "race": "...", "bearoff": "...", "over": "..."
    }
}
```

#### Phase 4: Deployment Packaging

**Tasks:**

- [x] **4.1** Create `Dockerfile` (multi-stage build with uv)
- [x] **4.2** Create `.dockerignore`
- [x] **4.3** Create `render.yaml` Blueprint
- [x] **4.4** Add health check endpoint
- [x] **4.5** Test Docker build locally

**Dockerfile:**

```dockerfile
# syntax=docker/dockerfile:1

FROM python:3.13-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
ENV UV_NO_DEV=1
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project
COPY src/ ./src/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-editable

FROM python:3.13-slim
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
ENV MCP_TRANSPORT=http
ENV PORT=10000
EXPOSE ${PORT}
CMD ["python", "-m", "bb_gnubg_mcp"]
```

**render.yaml:**

```yaml
services:
  - type: web
    runtime: docker
    name: bb-gnubg-mcp
    plan: starter
    region: oregon
    dockerfilePath: ./Dockerfile
    dockerContext: .
    healthCheckPath: /health
    autoDeploy: true
    envVars:
      - key: MCP_TRANSPORT
        value: http
      - key: PORT
        value: "10000"
      - key: API_KEY
        sync: false
```

**Health check endpoint:**

```python
from starlette.requests import Request
from starlette.responses import JSONResponse

@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "version": "0.1.0"})
```

#### Phase 5: Testing

**Tasks:**

- [x] **5.1** Unit tests for `resolve_board()` — all 3 formats, edge cases, validation errors
- [x] **5.2** Integration tests for each tool — verify labeled dict responses
- [x] **5.3** Round-trip test: boardState → tool call → verify output notation matches input perspective
- [x] **5.4** Auth test: verify HTTP requests without valid Bearer token are rejected
- [x] **5.5** Concurrency test: verify thread lock prevents state interleaving

**Key test cases for `resolve_board()`:**

| Input | Expected |
|-------|----------|
| Standard starting position as boardState JSON | Matches `board_from_position_id("4HPwATDgc/ABMA")` |
| Position ID `"4HPwATDgc/ABMA"` | Same 2x25 output |
| Raw 2x25 from `board_from_position_id` | Pass-through, identical |
| boardState with `"bar": 2` | Index 0 = 2 in the appropriate player's array |
| boardState with 13 checkers (2 borne off) | Sum = 13, valid |
| boardState with 16 checkers | Validation error |
| boardState with point `"0"` | Validation error (use `"bar"` instead) |
| boardState with point `"25"` | Validation error |
| Empty dict | Validation error |
| Position ID `""` | Validation error |
| Raw 2x25 with 3 rows | Validation error |
| boardState with unknown fields (`"score-moves"`) | Silently ignored |

## Error Handling Strategy

All gnubg exceptions are caught and wrapped in `ToolError` with user-friendly messages:

| gnubg Exception | MCP ToolError Message |
|---|---|
| `ValueError` (invalid board) | `"Invalid board: {details}"` |
| `ValueError` (invalid dice) | `"Invalid dice values: must be integers 1-6"` |
| `TypeError` (wrong param type) | `"Invalid parameter type: {details}"` |
| `RuntimeError` (OSR DB unavailable) | `"One-sided race database not available for this position"` |
| Any other exception | Masked by `mask_error_details=True` → `"Internal error"` |

Pre-validation in `resolve_board()` catches malformed input before it reaches the C extension, preventing potential segfaults.

## Acceptance Criteria

### Functional Requirements

- [x] All 20 gnubg API functions are exposed as MCP tools
- [x]Board input accepts JSON boardState, Position ID, and raw 2x25 formats
- [x]All tool responses are labeled dicts (no raw tuples)
- [x]`best_move` returns move notation in player-perspective numbering
- [x]`probabilities` accepts string evaluation mode names
- [x]`classify` returns human-readable classification name
- [x]`rollout` and `cubeful_rollout` cap at MAX_ROLLOUT_GAMES
- [x]`get_constants` returns all constant groups with names and values
- [x]Optional `score`, `cube`, `seed` params on evaluation tools
- [x]State is reset to defaults before each call

### Non-Functional Requirements

- [x]Runs via `python -m bb_gnubg_mcp` with stdio transport (default)
- [x]Runs via `MCP_TRANSPORT=http python -m bb_gnubg_mcp` with streamable-http
- [x]HTTP mode requires `API_KEY` env var; refuses to start without it
- [x]Bearer token auth on all HTTP tool calls
- [x]Thread-safe concurrent HTTP requests via asyncio lock
- [x]Docker image builds successfully with multi-stage uv build
- [x]render.com Blueprint deploys from `render.yaml`
- [x]Health check at `GET /health` returns 200

### Quality Gates

- [x]`tests/test_board.py` passes — all format conversions correct
- [x]`tests/test_server.py` passes — all tools return expected shapes
- [x]Round-trip test: boardState → position_id → boardState produces identical result
- [x]Docker image builds and starts successfully
- [x]Local stdio test with Claude Code succeeds

## Dependencies & Prerequisites

| Dependency | Version | Purpose |
|---|---|---|
| `fastmcp` | >=2.0 | MCP server framework |
| `gnubg` | >=1.1.0a1 | GNU Backgammon neural network bindings |
| Python | >=3.13 | Runtime |
| `uv` | >=0.6 | Package management + Docker build |
| Docker | any | Container packaging |

## Risk Analysis & Mitigation

| Risk | Impact | Mitigation |
|---|---|---|
| gnubg C extension segfaults on bad input | Server crash | Pre-validate all inputs in `resolve_board()` before passing to C layer |
| Thread-unsafe global state in `gnubg.set.*` | Wrong results under concurrency | asyncio.Lock around all set+evaluate sequences |
| Rollout takes too long | Blocks server / render timeout | Cap ngames at 10,000; add tool-level timeout |
| gnubg alpha package instability | Build failures | Pin to exact version in uv.lock |
| Point number mapping wrong | All analysis incorrect | Derive mapping empirically from known starting position; round-trip tests |
| render.com cold start too slow | Health check fails | Pre-load gnubg at import time; use starter plan (no sleep) |

## References

### Internal
- Brainstorm: `docs/brainstorms/2026-02-21-gnubg-mcp-server-brainstorm.md`
- API docs: `docs/api.rst`
- Existing usage: `test.py`
- Concepts: `docs/concepts.rst`

### External
- [FastMCP Documentation](https://gofastmcp.com)
- [FastMCP Tools](https://gofastmcp.com/servers/tools)
- [FastMCP Middleware](https://gofastmcp.com/servers/middleware)
- [FastMCP Running Servers](https://gofastmcp.com/deployment/running-server)
- [gnubg-nn-pypi on PyPI](https://pypi.org/project/gnubg/)
- [gnubg-nn-pypi GitHub](https://github.com/reayd-falmouth/gnubg-nn-pypi)
- [GNUBG Docs](https://gnubg.readthedocs.io/en/latest/)
- [uv Docker Guide](https://docs.astral.sh/uv/guides/integration/docker/)
- [Render Blueprint Spec](https://render.com/docs/blueprint-spec)
- [Docker on Render](https://render.com/docs/docker)
- [MCP Transport Spec](https://modelcontextprotocol.io/specification/2025-03-26/basic/transports)

### Related
- Existing MCP server: `bb-plays-mcp` (boardState format reference)
- BetterBackgammon Curriculum: `build_board_position` tool (point numbering reference)
