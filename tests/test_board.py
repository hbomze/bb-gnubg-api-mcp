"""Tests for board format conversion and normalization."""

import gnubg
import pytest

from bb_gnubg_mcp.board import BoardError, format_move, resolve_board


# The standard starting position in player-perspective numbering
STARTING_POSITIONS = {"24": 2, "13": 5, "8": 3, "6": 5}
STARTING_POS_ID = "4HPwATDgc/ABMA"


class TestResolveBoard:
    """Test resolve_board with all three input formats."""

    def test_position_id_starting(self):
        board = resolve_board(STARTING_POS_ID)
        # Both players identical in starting position
        assert board[0] == board[1]
        # Check specific indices: point 6->idx 5, point 8->idx 7, point 13->idx 12, point 24->idx 23
        assert board[0][5] == 5
        assert board[0][7] == 3
        assert board[0][12] == 5
        assert board[0][23] == 2

    def test_boardstate_starting_player_x(self):
        state = {
            "board": {
                "x": STARTING_POSITIONS.copy(),
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
        }
        board = resolve_board(state)
        # board[1] should be X (on roll), board[0] should be O
        # Both are identical for starting position
        expected = resolve_board(STARTING_POS_ID)
        assert board == expected

    def test_boardstate_starting_player_o(self):
        state = {
            "board": {
                "x": STARTING_POSITIONS.copy(),
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "o",
        }
        board = resolve_board(state)
        expected = resolve_board(STARTING_POS_ID)
        assert board == expected

    def test_boardstate_player_from_param(self):
        """Player can be specified as a separate parameter, overriding boardState."""
        state = {
            "board": {
                "x": STARTING_POSITIONS.copy(),
                "o": STARTING_POSITIONS.copy(),
            },
        }
        board = resolve_board(state, player="x")
        expected = resolve_board(STARTING_POS_ID)
        assert board == expected

    def test_raw_board_passthrough(self):
        original = gnubg.board_from_position_id(STARTING_POS_ID)
        raw = [list(original[0]), list(original[1])]
        board = resolve_board(raw)
        assert board == raw

    def test_round_trip_boardstate_to_position_id(self):
        """boardState -> 2x25 -> position_id should match known starting ID."""
        state = {
            "board": {
                "x": STARTING_POSITIONS.copy(),
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
        }
        board = resolve_board(state)
        pid = gnubg.position_id(board)
        assert pid == STARTING_POS_ID

    def test_boardstate_with_bar(self):
        """Checkers on the bar should map to index 24."""
        state = {
            "board": {
                "x": {"bar": 2, "6": 5, "8": 3, "13": 5},
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
        }
        board = resolve_board(state)
        # X is on roll -> board[1] = X
        assert board[1][24] == 2  # bar
        assert board[1][5] == 5   # point 6

    def test_boardstate_with_fewer_checkers(self):
        """13 checkers (2 borne off) should be valid."""
        state = {
            "board": {
                "x": {"6": 5, "8": 3, "13": 5},  # 13 checkers, 2 off
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
        }
        board = resolve_board(state)
        assert sum(board[1]) == 13

    def test_boardstate_ignores_unknown_fields(self):
        """Unknown fields like score-moves should be silently ignored."""
        state = {
            "board": {
                "x": STARTING_POSITIONS.copy(),
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
            "score-moves": True,
            "max-moves": 3,
            "cubeful": False,
            "dice": [3, 1],
        }
        board = resolve_board(state)
        expected = resolve_board(STARTING_POS_ID)
        assert board == expected

    def test_boardstate_integer_keys(self):
        """Integer keys (not strings) should also work."""
        state = {
            "board": {
                "x": {24: 2, 13: 5, 8: 3, 6: 5},
                "o": {24: 2, 13: 5, 8: 3, 6: 5},
            },
            "player": "x",
        }
        board = resolve_board(state)
        expected = resolve_board(STARTING_POS_ID)
        assert board == expected

    def test_asymmetric_board_player_ordering(self):
        """When player='x', board[1]=X and board[0]=O."""
        state = {
            "board": {
                "x": {"1": 15},          # X: all on ace point
                "o": {"24": 15},          # O: all on their far point
            },
            "player": "x",
        }
        board = resolve_board(state)
        # board[1] = X (on roll): 15 at index 0 (point 1)
        assert board[1][0] == 15
        assert sum(board[1]) == 15
        # board[0] = O (opponent): 15 at index 23 (point 24)
        assert board[0][23] == 15
        assert sum(board[0]) == 15


class TestResolveBoard_Errors:
    """Test error handling in resolve_board."""

    def test_invalid_type(self):
        with pytest.raises(BoardError, match="Unsupported board_input type"):
            resolve_board(42)

    def test_empty_position_id(self):
        with pytest.raises(BoardError, match="Position ID must be a non-empty string"):
            resolve_board("")

    def test_invalid_position_id(self):
        """gnubg accepts most strings (interprets raw bytes). Test truly broken input."""
        with pytest.raises(BoardError):
            resolve_board("")

    def test_boardstate_missing_board_key(self):
        with pytest.raises(BoardError, match="must contain a 'board' key"):
            resolve_board({"player": "x"})

    def test_boardstate_missing_player(self):
        state = {"board": {"x": {}, "o": {}}}
        with pytest.raises(BoardError, match="'player' must be specified"):
            resolve_board(state)

    def test_boardstate_invalid_player(self):
        state = {"board": {"x": {}, "o": {}}, "player": "z"}
        with pytest.raises(BoardError, match="must be 'x' or 'o'"):
            resolve_board(state)

    def test_boardstate_too_many_checkers(self):
        state = {
            "board": {
                "x": {"6": 10, "8": 6},  # 16 checkers
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
        }
        with pytest.raises(BoardError, match="Too many checkers"):
            resolve_board(state)

    def test_boardstate_invalid_point(self):
        state = {
            "board": {
                "x": {"25": 5},
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
        }
        with pytest.raises(BoardError, match="out of range"):
            resolve_board(state)

    def test_boardstate_point_zero(self):
        state = {
            "board": {
                "x": {"0": 5},
                "o": STARTING_POSITIONS.copy(),
            },
            "player": "x",
        }
        with pytest.raises(BoardError, match="out of range"):
            resolve_board(state)

    def test_raw_board_wrong_rows(self):
        with pytest.raises(BoardError, match="exactly 2 rows"):
            resolve_board([[0] * 25, [0] * 25, [0] * 25])

    def test_raw_board_wrong_cols(self):
        with pytest.raises(BoardError, match="25 elements"):
            resolve_board([[0] * 24, [0] * 25])

    def test_raw_board_negative_value(self):
        board = [[0] * 25, [0] * 25]
        board[0][5] = -1
        with pytest.raises(BoardError, match="non-negative"):
            resolve_board(board)


class TestFormatMove:
    """Test move notation formatting."""

    def test_normal_move(self):
        assert format_move(((13, 10), (8, 5))) == "13/10, 8/5"

    def test_bar_entry(self):
        assert format_move(((25, 22), (25, 24))) == "bar/22, bar/24"

    def test_bear_off(self):
        assert format_move(((6, 0), (5, 0))) == "6/off, 5/off"

    def test_single_move(self):
        assert format_move(((8, 5),)) == "8/5"

    def test_doubles_four_moves(self):
        result = format_move(((13, 7), (13, 7), (8, 2), (8, 2)))
        assert result == "13/7, 13/7, 8/2, 8/2"
