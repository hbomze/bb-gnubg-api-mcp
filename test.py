# API site https://gnubg.readthedocs.io/en/latest/api.html

import gnubg as bg
# Board ↔ ID conversions (board_from_position_id, board_from_position_key, key_of_board, position_id)
board = bg.board_from_position_id("4HPwATDgc/ABMA")
print("board", board)
print("key_of_board", bg.key_of_board(board))
print("position_id", bg.position_id(board))

dice = (3, 5)

# Position classification (classify) & public-evaluation best move (pub_best_move)
print("classify", bg.classify(board))
print("pub_best_move", bg.pub_best_move(board, *dice))

# Dice utilities (roll) & cube utilities (best_move, pub_eval_score)
print("dice", bg.roll())
print("best_move", bg.best_move(board, *dice, n=2, s=b'X'))
print("pub_eval_score", bg.pub_eval_score(board))

# Legal-move enumeration (moves) & probabilistic evaluation (probabilities)
print("moves", bg.moves(board, *dice, True))
print("probabilities", bg.probabilities(board, *dice))
win, gamm, bg, equity, unknown = bg.probabilities(board, 4)
print(f"Win: {win:.3f}, Gammon: {gamm:.3f}, Backgammon: {bg:.3f}, Equity: {equity:.3f}, Unknown: {unknown:.3f}")


"""
Engine initialization & data loading (neural-net weights, opening-book, bear-off tables)
Bear-off tools (bearoff_id_2_pos, bearoff_probabilities)
Monte-Carlo rollouts (rollout, cubeful_rollout)
Equity lookup (equities.value(xAway, oAway))
Runtime engine tuning via the set submodule

https://gnubg.readthedocs.io/en/latest/api.html#probabilities
"""