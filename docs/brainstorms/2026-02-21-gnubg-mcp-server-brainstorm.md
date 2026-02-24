# Brainstorm: GNUBG MCP Server

**Date:** 2026-02-21
**Status:** Ready for planning

## What We're Building

An MCP server that exposes all functions from the `gnubg-nn-pypi` Python package as MCP tools. The server wraps GNU Backgammon's neural network evaluation engine, making position analysis, move finding, rollouts, and board utilities available to LLM agents via the Model Context Protocol.

The server must run both locally (stdio transport for Claude Desktop / Claude Code) and remotely (streamable-http transport on render.com with Docker).

## Why This Approach

### Multi-format board input
The gnubg library uses a 2x25 nested list internally, which is unfriendly for LLM callers. We accept three input formats and translate internally:

1. **JSON boardState** (preferred) — matches the existing `bb-plays-mcp` server format:
   ```json
   {
     "board": {
       "x": {"6": 5, "8": 3, "13": 5, "24": 2},
       "o": {"6": 5, "8": 3, "13": 5, "24": 2}
     },
     "player": "x",
     "dice": [6, 5],
     "cubeful": false
   }
   ```
2. **Position ID** — 14-character GNUBG string (e.g., `"4HPwATDgc/ABMA"`)
3. **Raw 2x25 array** — for advanced/direct use

A shared `resolve_board()` helper normalizes any input to the 2x25 format gnubg requires.

### Stateless per-call configuration
The raw gnubg API has stateful `set.*` functions (seed, score, cube, equities). Instead of exposing these as separate tools, we pass configuration as optional parameters on each evaluation tool call. This keeps the server stateless and safe for concurrent use.

### Single entry point, dual transport
One codebase with a `--transport` flag (or `TRANSPORT` env var):
- `stdio` (default) — for local Claude Desktop / Claude Code use
- `streamable-http` — for render.com deployment

### API key auth for remote
When running in HTTP mode, checks `Authorization: Bearer <key>` against an `API_KEY` env var. Skipped entirely for stdio transport.

## Key Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Board input format | Multi-format (boardState JSON, Position ID, raw 2x25) | Consistency with bb-plays-mcp; friendly for LLM callers |
| State management | Stateless per-call params | Safe for concurrent use; no session coupling |
| Transport | Single entry point, flag-switched | Less code to maintain; one Dockerfile |
| Deployment | Dockerfile on render.com | Full control over native C extension environment |
| Auth | API key via Bearer header (HTTP only) | Simple, sufficient for personal/team use |
| Tool scope | All ~20 functions from API docs | Maximum capability |
| MCP SDK | FastMCP (mcp package v1.25+) | Decorator-based, auto schema generation |
| Python version | 3.13 (matches existing project) | Required by gnubg dependency |

## Tools to Expose

### Board Conversion Tools
- `board_from_position_id` — Position ID string to board
- `board_from_position_key` — Position key string to board
- `position_id` — Board to Position ID string
- `key_of_board` — Board to position key string

### Position Analysis Tools
- `classify` — Classify position (contact, race, crashed, bearoff, over)
- `probabilities` — Win/gammon/backgammon probabilities
- `pub_eval_score` — Fast heuristic evaluation score

### Move Tools
- `best_move` — Best move via neural network evaluation (configurable ply)
- `pub_best_move` — Best move via public (non-neural) evaluation
- `moves` — All legal moves for a board + dice

### Simulation Tools
- `rollout` — Cubeless Monte Carlo rollout
- `cubeful_rollout` — Cubeful rollout for match play

### Bearoff Tools
- `bearoff_id_2_pos` — Bearoff ID to 6-point position
- `bearoff_probabilities` — Probability distribution for bearoff position
- `one_checker_race` — Win probability for one-checker race

### Utility Tools
- `roll` — Simulate a dice roll
- `equities_value` — Match equity table lookup

### Constants (exposed as tool or resource)
- Position class constants: `c_bearoff`, `c_race`, `c_crashed`, `c_contact`, `c_over`, `c_backcontain`
- Ply constants: `p_0plus1`, `p_1sbear`, `p_1srace`, `p_bearoff`, `p_osr`, `p_prune`, `p_race`
- Rollout type constants: `ro_auto`, `ro_race`, `ro_bearoff`, `ro_over`

## Project Structure

```
bb-gnubg-mcp/
├── src/bb_gnubg_mcp/
│   ├── __init__.py
│   ├── __main__.py        # entry point (python -m bb_gnubg_mcp)
│   ├── server.py           # FastMCP server + all tool definitions
│   └── board.py            # board format conversion/normalization
├── tests/
│   ├── test_board.py       # board conversion tests
│   └── test_tools.py       # tool integration tests
├── docs/
│   ├── api.rst
│   └── ...
├── Dockerfile
├── render.yaml             # render.com service definition
├── pyproject.toml
└── README.md
```

## Open Questions

1. **Constants exposure** — Should position/ply/rollout type constants be MCP tools that return values, or MCP resources? Tools are simpler; resources are more semantically correct.
2. **Error handling** — Should gnubg exceptions bubble up as MCP errors or be caught and returned as structured error responses?
3. **Rate limiting** — Any need for rate limiting on the render.com deployment beyond API key auth?

## Next Steps

Run `/workflows:plan` to create a detailed implementation plan.
