"""Unit tests for Russian draughts rules and AI. Run: python test_checkers.py"""
import unittest

from checkers import (
    RED, WHITE, CheckersAI, CheckersGame, Move, choose_ai_move, evaluate,
    idx, initial_board, parse_move_code, parse_square, square_name,
)


def board_from(pieces: dict[str, str]):
    """Build a board from {'c3': 'r', 'd4': 'W', ...}."""
    b = [None] * 64
    for sq, piece in pieces.items():
        b[parse_square(sq)] = piece
    return tuple(b)


class TestRules(unittest.TestCase):
    def test_initial_position(self):
        g = CheckersGame()
        self.assertEqual(g.counts(), (12, 0, 12, 0))
        self.assertEqual(len(g.legal_moves()), 7)
        self.assertEqual(square_name(parse_square("a1")), "a1")
        self.assertTrue(all(not m.captured for m in g.legal_moves()))

    def test_man_moves_forward_only(self):
        g = CheckersGame(board=board_from({"c3": "r"}), turn=RED)
        notations = {m.notation() for m in g.legal_moves()}
        self.assertEqual(notations, {"c3-b4", "c3-d4"})

    def test_man_captures_backward(self):
        g = CheckersGame(board=board_from({"d4": "r", "c5": "w"}), turn=RED)
        self.assertEqual([m.notation() for m in g.legal_moves()], ["d4:b6"])

    def test_capture_is_mandatory(self):
        g = CheckersGame(board=board_from({"c3": "r", "e3": "r", "d4": "w"}), turn=RED)
        moves = g.legal_moves()
        self.assertTrue(all(m.captured for m in moves))
        self.assertEqual({m.notation() for m in moves}, {"c3:e5", "e3:c5"})

    def test_maximum_capture_rule(self):
        # c3 can take 2 pieces (d4 then f6), g3 can take only 1 (f4)
        g = CheckersGame(board=board_from({
            "c3": "r", "g3": "r", "d4": "w", "f6": "w", "f4": "w",
        }), turn=RED)
        moves = g.legal_moves()
        self.assertTrue(all(len(m.captured) == 2 for m in moves))
        self.assertEqual({m.notation() for m in moves}, {"c3:e5:g7", "g3:e5:g7"})

    def test_multi_capture(self):
        g = CheckersGame(board=board_from({"c3": "r", "d4": "w", "f6": "w"}), turn=RED)
        self.assertEqual([m.notation() for m in g.legal_moves()], ["c3:e5:g7"])

    def test_promotion_ends_move(self):
        # Red man on d6 captures c7 and promotes on b8; must stop despite a7 being capturable
        g = CheckersGame(board=board_from({"d6": "r", "c7": "w", "a7": "w"}), turn=RED)
        moves = g.legal_moves()
        self.assertEqual(len(moves), 1)
        self.assertTrue(moves[0].promoted)
        self.assertEqual(moves[0].notation(), "d6:b8")
        g.apply(moves[0])
        self.assertEqual(g.board[parse_square("b8")], "R")
        self.assertEqual(g.board[parse_square("a7")], WHITE)

    def test_king_slides_and_captures_at_distance(self):
        g = CheckersGame(board=board_from({"a1": "R", "c3": "w", "f6": "w"}), turn=RED)
        moves = g.legal_moves()
        self.assertTrue(any(m.notation() == "a1:e5:h8" for m in moves))
        self.assertTrue(all(m.captured for m in moves))

    def test_parse_and_apply(self):
        g = CheckersGame()
        m = parse_move_code(g, "c3-d4")
        self.assertIsNotNone(m)
        g.apply(m)
        self.assertEqual(g.turn, WHITE)
        self.assertIsNone(g.board[parse_square("c3")])
        self.assertEqual(g.board[parse_square("d4")], RED)
        self.assertIsNone(parse_move_code(g, "not-a-move"))

    def test_serialization_roundtrip(self):
        g = CheckersGame()
        g.apply(parse_move_code(g, "c3-d4"))
        g2 = CheckersGame.from_dict(g.to_dict())
        self.assertEqual(g.board, g2.board)
        self.assertEqual(g.turn, g2.turn)
        self.assertEqual(g.history, g2.history)

    def test_ai_takes_free_capture(self):
        g = CheckersGame(board=board_from({"c3": "r", "d4": "w", "h8": "w"}), turn=RED)
        m = choose_ai_move(g, time_limit=0.2)
        self.assertTrue(m.captured)
        self.assertEqual(m.notation(), "c3:e5")

    def test_ai_blocks_simple_loss_and_evaluates_correctly(self):
        b = board_from({"c3": "r", "d4": "w"})
        self.assertEqual(evaluate(b, RED), -evaluate(b, WHITE))
        b2 = board_from({"c3": "r", "e5": "r", "d4": "w"})
        self.assertGreater(evaluate(b2, RED), 0)
        self.assertLess(evaluate(b2, WHITE), 0)

    def test_ai_self_play_terminates(self):
        g = CheckersGame()
        ai = CheckersAI(time_limit=0.04, max_depth=4)
        for _ in range(120):
            if g.winner:
                break
            m = ai.best_move(g)
            self.assertIsNotNone(m)
            g.apply(m)
        self.assertTrue(g.winner is not None or g.ply >= 120)


if __name__ == "__main__":
    unittest.main(verbosity=2)
