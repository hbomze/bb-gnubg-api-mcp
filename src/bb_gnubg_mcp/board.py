"""Board format conversion and normalization.

Converts between three board representations:
1. JSON boardState dict (bb-plays-mcp compatible)
2. GNUBG Position ID string (14 chars)
3. Raw 2x25 nested list (gnubg internal format)

Board array layout (per player):
  - Indices 0-23: points 1-24 from that player's perspective (index = point - 1)
  - Index 24: bar

Player ordering in the 2x25 array:
  - board[1] = player on roll (mover)
  - board[0] = opponent

Move notation (from gnubg):
  - 25 = entering from bar
  - 1-24 = board points
  - 0 = bearing off
"""

from __future__ import annotations

from typing import Any

import gnubg


class BoardError(Exception):
    """Raised when board input is invalid."""


def resolve_board(board_input: Any, player: str | None = None) -> list[list[int]]:
    """Normalize any supported board format to a 2x25 nested list.

    Args:
        board_input: One of:
            - dict with "board" key (JSON boardState format)
            - str (14-char GNUBG Position ID)
            - list of 2 lists of 25 ints (raw 2x25)
        player: Who is on roll ("x" or "o"). Required for boardState format
            to determine board[0]/board[1] ordering. Ignored for Position ID
            and raw 2x25 (which are already in gnubg's internal format).

    Returns:
        A 2x25 nested list in gnubg's format where board[1] is the mover.

    Raises:
        BoardError: If the input is malformed or invalid.
    """
    if isinstance(board_input, str):
        return _from_position_id(board_input)
    if isinstance(board_input, dict):
        return _from_board_state(board_input, player)
    if isinstance(board_input, list):
        return _validate_raw_board(board_input)
    raise BoardError(
        f"Unsupported board_input type: {type(board_input).__name__}. "
        "Expected dict (boardState), str (Position ID), or list (2x25 array)."
    )


def format_move(move_tuples: tuple | list, player_on_roll: str | None = None) -> str:
    """Convert gnubg move tuples to human-readable notation.

    Args:
        move_tuples: Sequence of (from, to) pairs from gnubg.
        player_on_roll: Not used currently; reserved for future perspective handling.

    Returns:
        Standard backgammon notation string, e.g. "13/10, 8/5".
    """
    parts = []
    for frm, to in move_tuples:
        frm_str = "bar" if frm == 25 else ("off" if frm == 0 else str(frm))
        to_str = "off" if to == 0 else ("bar" if to == 25 else str(to))
        parts.append(f"{frm_str}/{to_str}")
    return ", ".join(parts)


def _from_position_id(pos_id: str) -> list[list[int]]:
    """Convert a 14-character GNUBG Position ID to 2x25 board."""
    if not pos_id or not isinstance(pos_id, str):
        raise BoardError("Position ID must be a non-empty string.")
    try:
        board = gnubg.board_from_position_id(pos_id)
    except (ValueError, TypeError) as e:
        raise BoardError(f"Invalid Position ID '{pos_id}': {e}") from e
    return [list(board[0]), list(board[1])]


def _from_board_state(state: dict, player: str | None) -> list[list[int]]:
    """Convert JSON boardState dict to 2x25 board.

    The boardState format uses player-perspective point numbering:
      {"board": {"x": {"6": 5, "8": 3, ...}, "o": {"6": 5, ...}}}

    Point N maps to index N-1 in the player's array.
    "bar" maps to index 24.
    """
    board_data = state.get("board")
    if not isinstance(board_data, dict):
        raise BoardError("boardState must contain a 'board' key with 'x' and 'o' sub-keys.")

    x_positions = board_data.get("x")
    o_positions = board_data.get("o")
    if not isinstance(x_positions, dict) or not isinstance(o_positions, dict):
        raise BoardError("board.x and board.o must be dicts mapping point numbers to checker counts.")

    # Determine player on roll from boardState or explicit parameter
    on_roll = player or state.get("player")
    if not on_roll:
        raise BoardError("'player' must be specified (either as parameter or in boardState).")
    on_roll = on_roll.lower()
    if on_roll not in ("x", "o"):
        raise BoardError(f"'player' must be 'x' or 'o', got '{on_roll}'.")

    x_array = _positions_to_array(x_positions, "x")
    o_array = _positions_to_array(o_positions, "o")

    # board[1] = player on roll, board[0] = opponent
    if on_roll == "x":
        return [o_array, x_array]
    else:
        return [x_array, o_array]


def _positions_to_array(positions: dict, label: str) -> list[int]:
    """Convert a point-number → checker-count dict to a 25-element array.

    Points 1-24 map to indices 0-23.
    "bar" maps to index 24.
    """
    arr = [0] * 25
    total = 0
    for key, count in positions.items():
        key_str = str(key).lower().strip()
        if key_str == "bar":
            idx = 24
        else:
            try:
                point = int(key_str)
            except (ValueError, TypeError):
                raise BoardError(f"Invalid point key '{key}' for {label}. Must be 1-24 or 'bar'.")
            if point < 1 or point > 24:
                raise BoardError(f"Point {point} out of range for {label}. Must be 1-24.")
            idx = point - 1

        if not isinstance(count, (int, float)) or count < 0:
            raise BoardError(f"Checker count for {label} point {key} must be a non-negative integer.")
        count = int(count)
        arr[idx] = count
        total += count

    if total > 15:
        raise BoardError(f"Too many checkers for {label}: {total} (max 15).")
    return arr


def _validate_raw_board(board: list) -> list[list[int]]:
    """Validate and normalize a raw 2x25 board array."""
    if len(board) != 2:
        raise BoardError(f"Raw board must have exactly 2 rows, got {len(board)}.")
    for i, row in enumerate(board):
        if not isinstance(row, (list, tuple)):
            raise BoardError(f"Board row {i} must be a list, got {type(row).__name__}.")
        if len(row) != 25:
            raise BoardError(f"Board row {i} must have 25 elements, got {len(row)}.")
        for j, val in enumerate(row):
            if not isinstance(val, (int, float)):
                raise BoardError(f"Board[{i}][{j}] must be an integer, got {type(val).__name__}.")
            if int(val) < 0:
                raise BoardError(f"Board[{i}][{j}] must be non-negative, got {val}.")
    return [list(int(v) for v in board[0]), list(int(v) for v in board[1])]
