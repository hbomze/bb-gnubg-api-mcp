"""Integration tests for the MCP server tools.

Tests call tools via FastMCP's direct call_tool() to verify:
- Correct response structure (labeled dicts, not raw tuples)
- Board input format acceptance (boardState, Position ID, raw 2x25)
- Error handling (invalid inputs produce ToolError)
- Round-trip consistency
"""

from __future__ import annotations

import gnubg
import pytest

from bb_gnubg_mcp.server import mcp

STARTING_POS_ID = "4HPwATDgc/ABMA"
STARTING_POSITIONS = {"24": 2, "13": 5, "8": 3, "6": 5}
STARTING_BOARD_STATE = {
    "board": {"x": STARTING_POSITIONS.copy(), "o": STARTING_POSITIONS.copy()},
    "player": "x",
}


async def call(tool_name: str, args: dict) -> dict:
    """Call a tool and return the structured content dict."""
    result = await mcp.call_tool(tool_name, args)
    return result.structured_content


# =============================================================================
# Board Conversion Tools
# =============================================================================


class TestBoardFromPositionId:
    @pytest.mark.anyio
    async def test_returns_board_and_ids(self):
        data = await call("board_from_position_id", {"position_id": STARTING_POS_ID})
        assert data["position_id"] == STARTING_POS_ID
        assert "position_key" in data
        assert len(data["board"]) == 2
        assert len(data["board"][0]) == 25
        assert len(data["board"][1]) == 25


class TestBoardFromPositionKey:
    @pytest.mark.anyio
    async def test_round_trip(self):
        d1 = await call("board_from_position_id", {"position_id": STARTING_POS_ID})
        key = d1["position_key"]
        d2 = await call("board_from_position_key", {"position_key": key})
        assert d2["position_id"] == STARTING_POS_ID
        assert d2["board"] == d1["board"]


class TestPositionId:
    @pytest.mark.anyio
    async def test_from_boardstate(self):
        data = await call("position_id", {"board_input": STARTING_BOARD_STATE})
        assert data["position_id"] == STARTING_POS_ID

    @pytest.mark.anyio
    async def test_from_position_id_string(self):
        data = await call("position_id", {"board_input": STARTING_POS_ID})
        assert data["position_id"] == STARTING_POS_ID


class TestKeyOfBoard:
    @pytest.mark.anyio
    async def test_returns_string_key(self):
        data = await call("key_of_board", {"board_input": STARTING_POS_ID})
        assert isinstance(data["position_key"], str)
        assert len(data["position_key"]) > 0


# =============================================================================
# Position Analysis Tools
# =============================================================================


class TestClassify:
    @pytest.mark.anyio
    async def test_starting_position_is_contact(self):
        data = await call("classify", {"board_input": STARTING_POS_ID})
        assert data["classification"] == "contact"
        assert isinstance(data["code"], int)


class TestProbabilities:
    @pytest.mark.anyio
    async def test_returns_five_probabilities(self):
        data = await call(
            "probabilities",
            {"board_input": STARTING_POS_ID, "evaluation_mode": "prune"},
        )
        for key in ("win", "win_gammon", "win_backgammon", "lose_gammon", "lose_backgammon"):
            assert key in data
            assert isinstance(data[key], float)
        assert 0 <= data["win"] <= 1
        assert 0 <= data["win_gammon"] <= 1

    @pytest.mark.anyio
    async def test_invalid_eval_mode(self):
        with pytest.raises(Exception, match="[Ii]nvalid"):
            await call(
                "probabilities",
                {"board_input": STARTING_POS_ID, "evaluation_mode": "invalid"},
            )


class TestPubEvalScore:
    @pytest.mark.anyio
    async def test_returns_score(self):
        data = await call("pub_eval_score", {"board_input": STARTING_POS_ID})
        assert "score" in data
        assert isinstance(data["score"], (int, float))


# =============================================================================
# Move Tools
# =============================================================================


class TestBestMove:
    @pytest.mark.anyio
    async def test_returns_move_and_notation(self):
        data = await call(
            "best_move",
            {"board_input": STARTING_POS_ID, "dice": [3, 1], "player": "x"},
        )
        assert "best_move" in data
        assert "best_move_notation" in data
        assert isinstance(data["best_move"], list)
        assert len(data["best_move"]) > 0
        for step in data["best_move"]:
            assert "from" in step
            assert "to" in step
        assert "/" in data["best_move_notation"]

    @pytest.mark.anyio
    async def test_with_boardstate_input(self):
        data = await call(
            "best_move",
            {"board_input": STARTING_BOARD_STATE, "dice": [6, 5], "player": "x"},
        )
        assert "best_move_notation" in data

    @pytest.mark.anyio
    async def test_with_alternatives(self):
        data = await call(
            "best_move",
            {"board_input": STARTING_POS_ID, "dice": [3, 1], "player": "x"},
        )
        assert "alternatives" in data
        assert isinstance(data["alternatives"], list)
        if data["alternatives"]:
            alt = data["alternatives"][0]
            assert "position_id" in alt

    @pytest.mark.anyio
    async def test_invalid_dice(self):
        with pytest.raises(Exception, match="[Dd]ice"):
            await call(
                "best_move",
                {"board_input": STARTING_POS_ID, "dice": [7, 1], "player": "x"},
            )


class TestPubBestMove:
    @pytest.mark.anyio
    async def test_returns_move(self):
        data = await call(
            "pub_best_move",
            {"board_input": STARTING_POS_ID, "dice": [3, 1], "player": "x"},
        )
        assert "move" in data
        assert "notation" in data
        assert isinstance(data["move"], list)


class TestMoves:
    @pytest.mark.anyio
    async def test_returns_legal_moves(self):
        data = await call(
            "moves",
            {"board_input": STARTING_POS_ID, "dice": [3, 1], "player": "x"},
        )
        assert "legal_moves" in data
        assert "count" in data
        assert data["count"] > 0
        move = data["legal_moves"][0]
        assert "notation" in move
        assert "steps" in move
        assert "position_key" in move

    @pytest.mark.anyio
    async def test_invalid_dice(self):
        with pytest.raises(Exception, match="[Dd]ice"):
            await call(
                "moves",
                {"board_input": STARTING_POS_ID, "dice": [7, 1], "player": "x"},
            )


# =============================================================================
# Bearoff Tools
# =============================================================================


class TestBearoffId2Pos:
    @pytest.mark.anyio
    async def test_returns_position(self):
        data = await call("bearoff_id_2_pos", {"bearoff_id": 1})
        assert "position" in data
        assert "points" in data
        assert isinstance(data["position"], list)
        assert len(data["position"]) == 6
        # ID 1 = 1 checker on point 1
        assert data["position"][0] == 1


class TestBearoffProbabilities:
    @pytest.mark.anyio
    async def test_returns_probabilities(self):
        data = await call("bearoff_probabilities", {"bearoff_id": 1})
        assert "probabilities" in data
        assert isinstance(data["probabilities"], list)


class TestOneCheckerRace:
    @pytest.mark.anyio
    async def test_returns_equity(self):
        data = await call("one_checker_race", {"pips": 6})
        assert "pips" in data
        assert data["pips"] == 6


# =============================================================================
# Utility Tools
# =============================================================================


class TestRoll:
    @pytest.mark.anyio
    async def test_returns_two_dice(self):
        data = await call("roll", {})
        assert "die1" in data
        assert "die2" in data
        assert "dice" in data
        assert 1 <= data["die1"] <= 6
        assert 1 <= data["die2"] <= 6
        assert data["dice"] == [data["die1"], data["die2"]]


class TestEquitiesValue:
    @pytest.mark.anyio
    async def test_equal_scores_return_zero(self):
        data = await call("equities_value", {"x_away": 5, "o_away": 5})
        assert "mwc" in data
        assert "x_away" in data
        assert "o_away" in data
        assert isinstance(data["mwc"], float)
        # Equal scores => 0.0 (even match)
        assert data["mwc"] == 0.0

    @pytest.mark.anyio
    async def test_asymmetric_scores(self):
        data = await call("equities_value", {"x_away": 3, "o_away": 7})
        assert isinstance(data["mwc"], float)
        # X closer to winning => positive equity
        assert data["mwc"] > 0


class TestGetConstants:
    @pytest.mark.anyio
    async def test_returns_all_groups(self):
        data = await call("get_constants", {})
        assert "position_classes" in data
        assert "evaluation_modes" in data
        assert "rollout_types" in data
        assert "contact" in data["position_classes"]
        assert "prune" in data["evaluation_modes"]
        assert "auto" in data["rollout_types"]


# =============================================================================
# Simulation Tools (slow — marked separately)
# =============================================================================


class TestRollout:
    @pytest.mark.anyio
    @pytest.mark.slow
    async def test_rollout_accepts_position_id(self):
        """Verify rollout accepts position ID (converted internally)."""
        data = await call(
            "rollout",
            {
                "board_input": STARTING_POS_ID,
                "player": "x",
                "ngames": 36,
                "ply": 0,
                "rollout_type": "auto",
            },
        )
        assert "win" in data
        assert "std_dev" in data
        assert "ngames" in data

    @pytest.mark.anyio
    @pytest.mark.slow
    async def test_cubeful_rollout_accepts_position_id(self):
        """Verify cubeful rollout accepts position ID."""
        data = await call(
            "cubeful_rollout",
            {
                "board_input": STARTING_POS_ID,
                "player": "x",
                "ngames": 36,
                "ply": 0,
            },
        )
        assert "win" in data
        assert "ngames" in data


# =============================================================================
# Cross-format consistency tests
# =============================================================================


class TestCrossFormat:
    @pytest.mark.anyio
    async def test_classify_same_for_all_formats(self):
        """classify should return the same result for all input formats."""
        board_raw = gnubg.board_from_position_id(STARTING_POS_ID)
        raw_list = [list(board_raw[0]), list(board_raw[1])]

        d1 = await call("classify", {"board_input": STARTING_POS_ID})
        d2 = await call("classify", {"board_input": STARTING_BOARD_STATE})
        d3 = await call("classify", {"board_input": raw_list})
        assert d1["classification"] == d2["classification"] == d3["classification"]

    @pytest.mark.anyio
    async def test_best_move_same_for_boardstate_and_posid(self):
        """best_move should give same result for boardState and Position ID."""
        d1 = await call(
            "best_move",
            {"board_input": STARTING_POS_ID, "dice": [3, 1], "player": "x"},
        )
        d2 = await call(
            "best_move",
            {"board_input": STARTING_BOARD_STATE, "dice": [3, 1], "player": "x"},
        )
        assert d1["best_move_notation"] == d2["best_move_notation"]
