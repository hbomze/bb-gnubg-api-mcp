"""MCP server exposing GNU Backgammon neural network evaluation tools."""

from __future__ import annotations

import asyncio
import os
from typing import Any, Literal

import gnubg
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from bb_gnubg_mcp.board import BoardError, format_move, resolve_board

mcp = FastMCP(
    name="bb-gnubg-mcp",
    version="0.1.0",
    instructions=(
        "GNU Backgammon neural network evaluation server. "
        "Accepts board positions as JSON boardState dicts, Position ID strings, "
        "or raw 2x25 arrays. All analysis tools return labeled dicts."
    ),
    mask_error_details=True,
)

# Lock for thread-safe access to gnubg.set.* global state
_gnubg_lock = asyncio.Lock()

# Max rollout games (configurable via env var)
MAX_ROLLOUT_GAMES = int(os.environ.get("MAX_ROLLOUT_GAMES", "10000"))

# --- Evaluation mode and constant mappings ---

EVAL_MODES = {
    "osr": gnubg.p_osr,
    "bearoff": gnubg.p_bearoff,
    "prune": gnubg.p_prune,
    "1sbear": gnubg.p_1sbear,
    "race": gnubg.p_race,
    "0plus1": gnubg.p_0plus1,
    "1srace": gnubg.p_1srace,
}

CLASSIFICATION_NAMES = {
    gnubg.c_over: "over",
    gnubg.c_bearoff: "bearoff",
    gnubg.c_race: "race",
    gnubg.c_crashed: "crashed",
    gnubg.c_contact: "contact",
}

ROLLOUT_TYPES = {
    "auto": gnubg.ro_auto,
    "race": gnubg.ro_race,
    "bearoff": gnubg.ro_bearoff,
    "over": gnubg.ro_over,
}


def _apply_config(
    score: list[int] | None = None,
    cube: dict | None = None,
    seed: int | None = None,
) -> None:
    """Reset gnubg global state to defaults, then apply overrides.

    gnubg.set.cube signature: cube(value) or cube(value, owner_bytes)
    where owner_bytes is b'X', b'O', or b'C' (centered).
    """
    gnubg.set.score(0, 0)
    gnubg.set.cube(1)  # centered at 1 (default)
    if score:
        gnubg.set.score(score[0], score[1])
    if cube:
        value = cube.get("value", 1)
        owner = cube.get("owner", "C").upper()
        gnubg.set.cube(value, owner.encode())
    if seed is not None:
        gnubg.set.seed(seed)


def _resolve_or_raise(board_input: Any, player: str | None = None) -> list[list[int]]:
    """Resolve board input or convert BoardError to ToolError."""
    try:
        return resolve_board(board_input, player)
    except BoardError as e:
        raise ToolError(str(e)) from e


def _validate_dice(dice: list[int]) -> tuple[int, int]:
    """Validate and return dice as a tuple."""
    if not dice or len(dice) != 2:
        raise ToolError("dice must be a list of exactly 2 integers.")
    d1, d2 = int(dice[0]), int(dice[1])
    if not (1 <= d1 <= 6 and 1 <= d2 <= 6):
        raise ToolError("Dice values must be integers 1-6.")
    return d1, d2


# =============================================================================
# Board Conversion Tools
# =============================================================================


@mcp.tool
def board_from_position_id(position_id: str) -> dict:
    """Convert a 14-character GNUBG Position ID to a board representation.

    Args:
        position_id: A 14-character GNUBG Position ID string (e.g. "4HPwATDgc/ABMA").

    Returns:
        Dict with the 2x25 board array and the position ID.
    """
    board = _resolve_or_raise(position_id)
    return {
        "board": board,
        "position_id": position_id,
        "position_key": gnubg.key_of_board(board),
    }


@mcp.tool
def board_from_position_key(position_key: str) -> dict:
    """Convert a GNUBG position key string to a board representation.

    Args:
        position_key: A GNUBG position key string.

    Returns:
        Dict with the 2x25 board array, position ID, and key.
    """
    try:
        board = gnubg.board_from_position_key(position_key)
    except (ValueError, TypeError) as e:
        raise ToolError(f"Invalid position key: {e}") from e
    board_list = [list(board[0]), list(board[1])]
    return {
        "board": board_list,
        "position_id": gnubg.position_id(board_list),
        "position_key": position_key,
    }


@mcp.tool
def position_id(board_input: dict | str | list, player: str | None = None) -> dict:
    """Convert a board to its 14-character GNUBG Position ID.

    Args:
        board_input: Board in any supported format (boardState dict, Position ID string, or 2x25 list).
        player: Who is on roll ("x" or "o"). Required if board_input is a boardState dict.

    Returns:
        Dict with the position ID string.
    """
    board = _resolve_or_raise(board_input, player)
    return {"position_id": gnubg.position_id(board)}


@mcp.tool
def key_of_board(board_input: dict | str | list, player: str | None = None) -> dict:
    """Convert a board to its GNUBG position key string.

    Args:
        board_input: Board in any supported format.
        player: Who is on roll ("x" or "o"). Required if board_input is a boardState dict.

    Returns:
        Dict with the position key string.
    """
    board = _resolve_or_raise(board_input, player)
    return {"position_key": gnubg.key_of_board(board)}


# =============================================================================
# Position Analysis Tools
# =============================================================================


@mcp.tool
def classify(board_input: dict | str | list, player: str | None = None) -> dict:
    """Classify a board position into one of GNUBG's position types.

    Args:
        board_input: Board in any supported format.
        player: Who is on roll ("x" or "o"). Required if board_input is a boardState dict.

    Returns:
        Dict with classification name and numeric code.
        Classifications: "over", "bearoff", "race", "crashed", "contact".
    """
    board = _resolve_or_raise(board_input, player)
    try:
        code = gnubg.classify(board)
    except (ValueError, TypeError) as e:
        raise ToolError(f"Classification failed: {e}") from e
    name = CLASSIFICATION_NAMES.get(code, f"unknown({code})")
    return {"classification": name, "code": code}


@mcp.tool
async def probabilities(
    board_input: dict | str | list,
    evaluation_mode: str = "prune",
    player: str | None = None,
    nr: int = 1296,
    score: list[int] | None = None,
    cube: dict | None = None,
    seed: int | None = None,
) -> dict:
    """Calculate win/gammon/backgammon probabilities for a position.

    Args:
        board_input: Board in any supported format.
        evaluation_mode: Evaluation strategy. One of: "prune", "race", "osr",
            "bearoff", "0plus1", "1sbear", "1srace".
        player: Who is on roll ("x" or "o"). Required if board_input is a boardState dict.
        nr: Number of rollouts for OSR mode (default 1296).
        score: Match score as [x_away, o_away]. Omit for money game.
        cube: Cube state as {"owner": "C"/"X"/"O", "value": 1, "centered": true}.
        seed: RNG seed for reproducibility.

    Returns:
        Dict with win, win_gammon, win_backgammon, lose_gammon, lose_backgammon probabilities.
    """
    board = _resolve_or_raise(board_input, player)
    mode = EVAL_MODES.get(evaluation_mode)
    if mode is None:
        raise ToolError(
            f"Invalid evaluation_mode '{evaluation_mode}'. "
            f"Valid modes: {', '.join(sorted(EVAL_MODES.keys()))}"
        )
    async with _gnubg_lock:
        _apply_config(score=score, cube=cube, seed=seed)
        try:
            result = gnubg.probabilities(board, mode, nr)
        except (ValueError, RuntimeError) as e:
            raise ToolError(f"Probability evaluation failed: {e}") from e
    return {
        "win": result[0],
        "win_gammon": result[1],
        "win_backgammon": result[2],
        "lose_gammon": result[3],
        "lose_backgammon": result[4],
    }


@mcp.tool
def pub_eval_score(board_input: dict | str | list, player: str | None = None) -> dict:
    """Compute a fast heuristic evaluation score using GNUBG's public (non-neural) model.

    Args:
        board_input: Board in any supported format.
        player: Who is on roll ("x" or "o"). Required if board_input is a boardState dict.

    Returns:
        Dict with the evaluation score. Positive favors the mover, negative favors opponent.
    """
    board = _resolve_or_raise(board_input, player)
    try:
        score = gnubg.pub_eval_score(board)
    except (ValueError, TypeError) as e:
        raise ToolError(f"Evaluation failed: {e}") from e
    return {"score": score}


# =============================================================================
# Move Tools
# =============================================================================


@mcp.tool
async def best_move(
    board_input: dict | str | list,
    dice: list[int],
    player: str = "x",
    ply: int = 0,
    score: list[int] | None = None,
    cube: dict | None = None,
    seed: int | None = None,
) -> dict:
    """Find the best move for a position and dice roll using neural network evaluation.

    Args:
        board_input: Board in any supported format.
        dice: Dice roll as [die1, die2], each 1-6.
        player: Who is on roll ("x" or "o"). Default "x".
        ply: Evaluation depth (0, 1, or 2). Higher is stronger but slower.
        score: Match score as [x_away, o_away]. Omit for money game.
        cube: Cube state as {"owner": "C"/"X"/"O", "value": 1, "centered": true}.
        seed: RNG seed for reproducibility.

    Returns:
        Dict with best_move notation, alternatives with probabilities, and board after move.
    """
    board = _resolve_or_raise(board_input, player)
    d1, d2 = _validate_dice(dice)
    side = player[0].upper().encode()

    async with _gnubg_lock:
        _apply_config(score=score, cube=cube, seed=seed)
        try:
            result = gnubg.best_move(board, d1, d2, n=ply, s=side, b=True, r=True, list=True)
        except (ValueError, TypeError) as e:
            raise ToolError(f"best_move failed: {e}") from e

    move_steps = result[0]
    board_after = result[1] if len(result) > 1 else None
    resign = result[2] if len(result) > 2 else None
    move_list = result[3] if len(result) > 3 else None

    response: dict[str, Any] = {
        "best_move": [{"from": f, "to": t} for f, t in move_steps],
        "best_move_notation": format_move(move_steps),
    }
    if board_after is not None:
        response["board_after"] = board_after
    if resign is not None:
        response["resign"] = resign
    if move_list:
        alternatives = []
        for alt in move_list:
            alt_entry: dict[str, Any] = {}
            if len(alt) >= 1:
                alt_entry["position_id"] = alt[0]
            if len(alt) >= 2:
                move_tuples = alt[1]
                if isinstance(move_tuples, (list, tuple)) and move_tuples and isinstance(move_tuples[0], (list, tuple)):
                    alt_entry["moves"] = format_move(move_tuples)
                else:
                    alt_entry["moves"] = str(move_tuples)
            if len(alt) >= 3:
                probs = alt[2]
                if isinstance(probs, (list, tuple)) and len(probs) >= 5:
                    alt_entry["probabilities"] = {
                        "win": probs[0],
                        "win_gammon": probs[1],
                        "win_backgammon": probs[2],
                        "lose_gammon": probs[3],
                        "lose_backgammon": probs[4],
                    }
            if len(alt) >= 4:
                alt_entry["equity"] = alt[3]
            alternatives.append(alt_entry)
        response["alternatives"] = alternatives

    return response


@mcp.tool
def pub_best_move(
    board_input: dict | str | list,
    dice: list[int],
    player: str = "x",
) -> dict:
    """Find the best move using GNUBG's public (non-neural, fast) evaluation.

    Args:
        board_input: Board in any supported format.
        dice: Dice roll as [die1, die2], each 1-6.
        player: Who is on roll ("x" or "o"). Default "x".

    Returns:
        Dict with move as from/to pairs and notation.
    """
    board = _resolve_or_raise(board_input, player)
    d1, d2 = _validate_dice(dice)
    try:
        flat = gnubg.pub_best_move(board, d1, d2)
    except (ValueError, RuntimeError) as e:
        raise ToolError(f"pub_best_move failed: {e}") from e

    # flat is [from1, to1, from2, to2, ...] — convert to pairs
    pairs = [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]
    return {
        "move": [{"from": f, "to": t} for f, t in pairs],
        "notation": format_move(pairs),
    }


@mcp.tool
def moves(
    board_input: dict | str | list,
    dice: list[int],
    player: str = "x",
) -> dict:
    """Generate all legal moves for a board and dice roll.

    Args:
        board_input: Board in any supported format.
        dice: Dice roll as [die1, die2], each 1-6.
        player: Who is on roll ("x" or "o"). Default "x".

    Returns:
        Dict with list of legal moves, each with notation, steps, and position key.
    """
    board = _resolve_or_raise(board_input, player)
    d1, d2 = _validate_dice(dice)
    try:
        raw_moves = gnubg.moves(board, d1, d2, True)
    except (ValueError, TypeError) as e:
        raise ToolError(f"Move generation failed: {e}") from e

    legal_moves = []
    for entry in raw_moves:
        pos_key = entry[0]
        steps = entry[1]
        legal_moves.append({
            "notation": format_move(steps),
            "steps": [{"from": f, "to": t} for f, t in steps],
            "position_key": pos_key,
        })
    return {"legal_moves": legal_moves, "count": len(legal_moves)}


# =============================================================================
# Simulation Tools
# =============================================================================


@mcp.tool(timeout=120.0)
async def rollout(
    board_input: dict | str | list,
    player: str = "x",
    ngames: int = 1296,
    ply: int = 0,
    rollout_type: str = "auto",
    score: list[int] | None = None,
    cube: dict | None = None,
    seed: int | None = None,
) -> dict:
    """Perform a cubeless Monte Carlo rollout of a position.

    Args:
        board_input: Board in any supported format.
        player: Who is on roll ("x" or "o"). Default "x".
        ngames: Number of games to simulate (default 1296, max configurable).
        ply: Evaluation depth per move (0, 1, or 2).
        rollout_type: Rollout mode: "auto", "race", "bearoff", "over".
        score: Match score as [x_away, o_away]. Omit for money game.
        cube: Cube state dict.
        seed: RNG seed for reproducibility.

    Returns:
        Dict with win probabilities and standard deviations.
    """
    board = _resolve_or_raise(board_input, player)
    ngames = min(ngames, MAX_ROLLOUT_GAMES)
    level = ROLLOUT_TYPES.get(rollout_type)
    if level is None:
        raise ToolError(
            f"Invalid rollout_type '{rollout_type}'. "
            f"Valid types: {', '.join(sorted(ROLLOUT_TYPES.keys()))}"
        )

    # rollout() requires a position key string, not a 2x25 board
    position_key = gnubg.position_id(board)

    async with _gnubg_lock:
        _apply_config(score=score, cube=cube, seed=seed)
        try:
            means, stddevs = gnubg.rollout(position_key, ngames=ngames, n=ply, level=level, std=True)
        except (ValueError, RuntimeError) as e:
            raise ToolError(f"Rollout failed: {e}") from e

    return {
        "win": means[0],
        "win_gammon": means[1],
        "win_backgammon": means[2],
        "lose_gammon": means[3],
        "lose_backgammon": means[4],
        "std_dev": {
            "win": stddevs[0],
            "win_gammon": stddevs[1],
            "win_backgammon": stddevs[2],
            "lose_gammon": stddevs[3],
            "lose_backgammon": stddevs[4],
        },
        "ngames": ngames,
    }


@mcp.tool(timeout=120.0)
async def cubeful_rollout(
    board_input: dict | str | list,
    player: str = "x",
    ngames: int = 576,
    ply: int = 0,
    score: list[int] | None = None,
    cube: dict | None = None,
    seed: int | None = None,
) -> dict:
    """Perform a cubeful rollout with doubling cube handling.

    Args:
        board_input: Board in any supported format.
        player: Who is on roll ("x" or "o"). Default "x".
        ngames: Number of games to simulate (default 576, max configurable).
        ply: Evaluation depth (0, 1, or 2).
        score: Match score as [x_away, o_away]. Omit for money game.
        cube: Cube state dict.
        seed: RNG seed for reproducibility.

    Returns:
        Dict with detailed rollout statistics including cubeful equity.
    """
    board = _resolve_or_raise(board_input, player)
    ngames = min(ngames, MAX_ROLLOUT_GAMES)
    side = player[0].upper()

    # cubeful_rollout() requires a position key string, not a 2x25 board
    position_key = gnubg.position_id(board)

    async with _gnubg_lock:
        _apply_config(score=score, cube=cube, seed=seed)
        try:
            result = gnubg.cubeful_rollout(position_key, ngames=ngames, side=side, ply=ply)
        except (ValueError, RuntimeError) as e:
            raise ToolError(f"Cubeful rollout failed: {e}") from e

    # Result is a 13-element tuple
    r = result
    return {
        "win": r[0] if len(r) > 0 else None,
        "win_gammon": r[1] if len(r) > 1 else None,
        "win_backgammon": r[2] if len(r) > 2 else None,
        "lose": r[3] if len(r) > 3 else None,
        "lose_gammon": r[4] if len(r) > 4 else None,
        "lose_backgammon": r[5] if len(r) > 5 else None,
        "equity": r[6] if len(r) > 6 else None,
        "equity_cubeful": r[7] if len(r) > 7 else None,
        "std_error": r[8] if len(r) > 8 else None,
        "confidence_interval": r[9] if len(r) > 9 else None,
        "cube_decisions": r[10] if len(r) > 10 else None,
        "take_point": r[11] if len(r) > 11 else None,
        "gammon_value": r[12] if len(r) > 12 else None,
        "ngames": ngames,
    }


# =============================================================================
# Bearoff Tools
# =============================================================================


@mcp.tool
def bearoff_id_2_pos(bearoff_id: int | list[int]) -> dict:
    """Convert a bearoff ID to a 6-point position tuple.

    Args:
        bearoff_id: Either an integer bearoff ID or a 6-element list.

    Returns:
        Dict with the 6-point position (checkers on points 1-6).
    """
    try:
        result = gnubg.bearoff_id_2_pos(bearoff_id)
    except (TypeError, ValueError) as e:
        raise ToolError(f"Invalid bearoff ID: {e}") from e
    return {
        "position": list(result),
        "points": {str(i + 1): v for i, v in enumerate(result)},
    }


@mcp.tool
def bearoff_probabilities(bearoff_id: int | list[int]) -> dict:
    """Get the probability distribution of bearing off in N moves.

    Args:
        bearoff_id: Either an integer bearoff ID or a 6-element list.

    Returns:
        Dict with probability distribution of bearing off in 1, 2, ..., N moves.
    """
    try:
        result = gnubg.bearoff_probabilities(bearoff_id)
    except (TypeError, ValueError) as e:
        raise ToolError(f"Invalid bearoff ID: {e}") from e
    return {
        "probabilities": list(result),
        "by_move": {str(i + 1): v for i, v in enumerate(result) if v > 0},
    }


@mcp.tool
def one_checker_race(pips: int) -> dict:
    """Estimate win probability for a one-checker bearoff race.

    Args:
        pips: Number of pips remaining to bear off a single checker.

    Returns:
        Dict with equity and standard deviation, or null if unsupported.
    """
    try:
        result = gnubg.one_checker_race(pips)
    except (ValueError, TypeError) as e:
        raise ToolError(f"One checker race failed: {e}") from e
    if result is None:
        return {"equity": None, "std_dev": None, "pips": pips}
    return {"equity": result[0], "std_dev": result[1], "pips": pips}


# =============================================================================
# Utility Tools
# =============================================================================


@mcp.tool
def roll() -> dict:
    """Simulate a roll of two six-sided dice.

    Returns:
        Dict with die1 and die2 values (1-6 each).
    """
    d1, d2 = gnubg.roll()
    return {"die1": d1, "die2": d2, "dice": [d1, d2]}


@mcp.tool
def equities_value(x_away: int, o_away: int) -> dict:
    """Look up match equity for a given match score.

    Args:
        x_away: Points player X needs to win the match (0-25).
        o_away: Points player O needs to win the match (0-25).

    Returns:
        Dict with match winning chance (MWC) for player X.
    """
    try:
        value = gnubg.equities.value(x_away, o_away)
    except (ValueError, TypeError) as e:
        raise ToolError(f"Equity lookup failed: {e}") from e
    return {
        "mwc": value,
        "x_away": x_away,
        "o_away": o_away,
    }


# =============================================================================
# Constants Tool
# =============================================================================


@mcp.tool
def get_constants() -> dict:
    """Get all GNUBG constant values used by other tools.

    Returns:
        Dict with position_classes, evaluation_modes, and rollout_types.
        Use these string names as parameter values in other tools.
    """
    return {
        "position_classes": {
            name: code for code, name in CLASSIFICATION_NAMES.items()
        },
        "evaluation_modes": {
            name: code for name, code in EVAL_MODES.items()
        },
        "rollout_types": {
            name: code for name, code in ROLLOUT_TYPES.items()
        },
    }
