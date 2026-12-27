"""Russian draughts (8x8) rules engine and fast alpha-beta AI.

Pure standard library — no external packages required.
Coordinates: rows 0..7 top to bottom, cols 0..7 left to right.
Dark (playable) squares satisfy (row + col) % 2 == 1.
Notation: a1..h8 where a1 = bottom-left dark square -> (7, 0).
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Iterable, NamedTuple

RED = "r"
WHITE = "w"
LETTERS = "abcdefgh"


def idx(r: int, c: int) -> int:
    return r * 8 + c


def rc(sq: int) -> tuple[int, int]:
    return divmod(sq, 8)


def is_dark(r: int, c: int) -> bool:
    return (r + c) % 2 == 1


def dark_squares() -> list[int]:
    return [idx(r, c) for r in range(8) for c in range(8) if is_dark(r, c)]


DARK_SQUARES = dark_squares()


def square_name(sq: int) -> str:
    r, c = rc(sq)
    return f"{LETTERS[c]}{8 - r}"


def parse_square(text: str) -> int:
    s = text.strip().lower()
    if len(s) != 2 or s[0] not in LETTERS or s[1] not in "12345678":
        raise ValueError(f"Noto'g'ri katak: {text}")
    r, c = 8 - int(s[1]), LETTERS.index(s[0])
    sq = idx(r, c)
    if not is_dark(r, c):
        raise ValueError(f"Bu katakda shashka yurmaydi: {text}")
    return sq


def owner(piece: str | None) -> str | None:
    return piece.lower() if piece else None


def is_king(piece: str | None) -> bool:
    return bool(piece and piece.isupper())


def opponent(player: str) -> str:
    return WHITE if player == RED else RED


def initial_board() -> tuple[str | None, ...]:
    b: list[str | None] = [None] * 64
    for sq in DARK_SQUARES:
        r, c = rc(sq)
        if r < 3:
            b[sq] = WHITE
        elif r > 4:
            b[sq] = RED
    return tuple(b)


class Move(NamedTuple):
    path: tuple[int, ...]          # start square followed by every landing square
    captured: tuple[int, ...] = () # squares of captured pieces
    promoted: bool = False

    def notation(self) -> str:
        sep = ":" if self.captured else "-"
        return sep.join(square_name(s) for s in self.path)


# ---------------------------------------------------------------------------
# Move generation
# ---------------------------------------------------------------------------

def _directions(king: bool, player: str) -> tuple[tuple[int, int], ...]:
    if king:
        return ((-1, -1), (-1, 1), (1, -1), (1, 1))
    # Russian draughts: men move forward, but may capture forward or backward.
    dr = -1 if player == RED else 1
    return ((dr, -1), (dr, 1))


def _capture_directions(king: bool, player: str) -> tuple[tuple[int, int], ...]:
    return ((-1, -1), (-1, 1), (1, -1), (1, 1))


def _promotes(piece: str, landing_row: int) -> bool:
    return not is_king(piece) and (
        (piece == RED and landing_row == 0) or (piece == WHITE and landing_row == 7)
    )


def _capture_sequences(
    board: tuple[str | None, ...],
    player: str,
    start: int,
    path: tuple[int, ...],
    captured: tuple[int, ...],
) -> list[Move]:
    """All complete capture sequences continuing from path[-1]."""
    piece = board[start]
    if piece is None:
        return []
    king = is_king(piece)
    r, c = rc(path[-1])
    results: list[Move] = []

    for dr, dc in _capture_directions(king, player):
        if king:
            # Slide until first occupied square along the diagonal.
            cr, cc = r + dr, c + dc
            while 0 <= cr < 8 and 0 <= cc < 8 and board[idx(cr, cc)] is None:
                cr += dr
                cc += dc
            if not (0 <= cr < 8 and 0 <= cc < 8):
                continue
            enemy = idx(cr, cc)
            if owner(board[enemy]) != opponent(player):
                continue
            # Any empty square strictly beyond the captured piece is a landing square.
            lr, lc = cr + dr, cc + dc
            while 0 <= lr < 8 and 0 <= lc < 8:
                land = idx(lr, lc)
                if board[land] is not None:
                    break
                if land not in path and land not in captured:
                    nb = list(board)
                    nb[start] = None
                    nb[land] = piece
                    nb[enemy] = None
                    results.extend(
                        _capture_sequences(
                            tuple(nb), player, land, path + (land,), captured + (enemy,)
                        )
                    )
                lr += dr
                lc += dc
        else:
            er, ec = r + dr, c + dc
            lr, lc = r + 2 * dr, c + 2 * dc
            if not (0 <= lr < 8 and 0 <= lc < 8):
                continue
            enemy, land = idx(er, ec), idx(lr, lc)
            if owner(board[enemy]) != opponent(player):
                continue
            if board[land] is not None or land in path or land in captured:
                continue
            promoted = _promotes(piece, lr)
            if promoted:
                # Promotion ends the move immediately (Russian draughts rule).
                results.append(Move(path + (land,), captured + (enemy,), True))
            else:
                nb = list(board)
                nb[start] = None
                nb[land] = piece
                nb[enemy] = None
                results.extend(
                    _capture_sequences(
                        tuple(nb), player, land, path + (land,), captured + (enemy,)
                    )
                )
    if not results and captured:
        return [Move(path, captured, False)]
    return results


def _maximal(board: tuple[str | None, ...], sequences: list[Move]) -> list[Move]:
    """Russian draughts: must capture the maximum number of pieces."""
    if not sequences:
        return []
    best = max(len(m.captured) for m in sequences)
    filtered = [m for m in sequences if len(m.captured) == best]
    # Tie-break: prefer capturing kings, then promoting.
    def score(m: Move) -> int:
        return sum(is_king(board[s]) for s in m.captured) * 2 + int(m.promoted)
    top = max(score(m) for m in filtered)
    return [m for m in filtered if score(m) == top]


def generate_moves(board: tuple[str | None, ...], player: str) -> list[Move]:
    captures: list[Move] = []
    quiet: list[Move] = []
    for start in DARK_SQUARES:
        piece = board[start]
        if owner(piece) != player:
            continue
        king = is_king(piece)
        r, c = rc(start)
        captures.extend(_capture_sequences(board, player, start, (start,), ()))
        if king:
            for dr, dc in _directions(True, player):
                cr, cc = r + dr, c + dc
                while 0 <= cr < 8 and 0 <= cc < 8 and board[idx(cr, cc)] is None:
                    quiet.append(Move((start, idx(cr, cc))))
                    cr += dr
                    cc += dc
        else:
            for dr, dc in _directions(False, player):
                lr, lc = r + dr, c + dc
                if 0 <= lr < 8 and 0 <= lc < 8 and board[idx(lr, lc)] is None:
                    quiet.append(Move((start, idx(lr, lc)), promoted=_promotes(piece, lr)))
    return _maximal(board, captures) if captures else quiet


# ---------------------------------------------------------------------------
# Game state
# ---------------------------------------------------------------------------

def _insufficient_material(board: tuple[str | None, ...]) -> bool:
    """Both sides down to a single king (or no captured pieces possible)."""
    r_men = sum(1 for s in DARK_SQUARES if board[s] == RED)
    w_men = sum(1 for s in DARK_SQUARES if board[s] == WHITE)
    total = sum(1 for s in DARK_SQUARES if board[s])
    return total <= 2 and r_men == 0 and w_men == 0


@dataclass
class CheckersGame:
    board: tuple[str | None, ...] = field(default_factory=initial_board)
    turn: str = RED
    winner: str | None = None          # RED, WHITE or "draw"
    halfmove_clock: int = 0            # plies without capture or man move
    ply: int = 0
    history: list[str] = field(default_factory=list)
    last_move: Move | None = None

    def legal_moves(self) -> list[Move]:
        if self.winner:
            return []
        return generate_moves(self.board, self.turn)

    def apply(self, move: Move) -> None:
        if self.winner:
            raise ValueError("O'yin tugagan")
        valid = self.legal_moves()
        if move not in valid:
            raise ValueError("Bu yurish qoidalarga mos emas")
        b = list(self.board)
        piece = b[move.path[0]]
        assert piece is not None
        for captured in move.captured:
            b[captured] = None
        b[move.path[0]] = None
        b[move.path[-1]] = piece.upper() if move.promoted else piece

        self.board = tuple(b)
        self.history.append(move.notation() + ("👑" if move.promoted else ""))
        self.last_move = move
        self.ply += 1
        self.halfmove_clock = 0 if move.captured or not is_king(piece) else self.halfmove_clock + 1

        nxt = opponent(self.turn)
        if not generate_moves(self.board, nxt):
            self.winner = self.turn
        elif self.halfmove_clock >= 40 or _insufficient_material(self.board):
            self.winner = "draw"
        else:
            self.turn = nxt

    def counts(self) -> tuple[int, int, int, int]:
        """(red_men, red_kings, white_men, white_kings)."""
        rm = rk = wm = wk = 0
        for s in DARK_SQUARES:
            p = self.board[s]
            if p == RED:
                rm += 1
            elif p == "R":
                rk += 1
            elif p == WHITE:
                wm += 1
            elif p == "W":
                wk += 1
        return rm, rk, wm, wk

    def to_dict(self) -> dict:
        return {
            "board": ["." if p is None else p for p in self.board],
            "turn": self.turn,
            "winner": self.winner,
            "halfmove_clock": self.halfmove_clock,
            "ply": self.ply,
            "history": self.history,
            "last_move": (
                {"path": list(self.last_move.path), "captured": list(self.last_move.captured),
                 "promoted": self.last_move.promoted}
                if self.last_move else None
            ),
        }

    @classmethod
    def from_dict(cls, data: dict) -> CheckersGame:
        board = tuple(None if p == "." else p for p in data["board"])
        last = data.get("last_move")
        lm = Move(tuple(last["path"]), tuple(last["captured"]), last["promoted"]) if last else None
        return cls(
            board=board,
            turn=data["turn"],
            winner=data.get("winner"),
            halfmove_clock=data.get("halfmove_clock", 0),
            ply=data.get("ply", 0),
            history=data.get("history", []),
            last_move=lm,
        )


def parse_move_code(game: CheckersGame, text: str) -> Move | None:
    """Parse move codes like 'c3-d4', 'c3:d4', 'c3:e5:g7', or 'c3:g7'."""
    cleaned = text.strip().lower().replace("→", "-").replace(">", "-")
    parts = [p for p in cleaned.replace(":", " ").replace("-", " ").replace(",", " ").split() if p]
    if not parts:
        return None
    try:
        squares = [parse_square(p) for p in parts]
    except ValueError:
        return None
    moves = game.legal_moves()
    for m in moves:
        if len(squares) == 2 and m.path[0] == squares[0] and m.path[-1] == squares[1]:
            return m
        if len(squares) == len(m.path) and tuple(squares) == m.path:
            return m
    return None


# ---------------------------------------------------------------------------
# AI: negamax with alpha-beta, iterative deepening, transposition table
# ---------------------------------------------------------------------------

MAN_VALUE = 100
KING_VALUE = 180
CENTER_SQUARES = {idx(r, c) for r in range(2, 6) for c in range(2, 6)}
HOME_ROW = {RED: 7, WHITE: 0}
PROMO_ROW = {RED: 0, WHITE: 7}


def evaluate(board: tuple[str | None, ...], player: str) -> int:
    """Static evaluation from `player`'s perspective (positive = good)."""
    score = 0
    rm = rk = wm = wk = 0
    for s in DARK_SQUARES:
        p = board[s]
        if p is None:
            continue
        r, c = rc(s)
        white_side = owner(p) == WHITE
        king = is_king(p)
        if white_side:
            wk += king
            wm += not king
        else:
            rk += king
            rm += not king
        val = KING_VALUE if king else MAN_VALUE
        if not king:
            advancement = r if white_side else (7 - r)
            val += advancement * 5
            if r == HOME_ROW[owner(p)]:
                val += 8
        if s in CENTER_SQUARES:
            val += 5
        if c in (0, 7):
            val -= 3  # edge men are harder to develop
        score += val if owner(p) == player else -val

    # In pure king endgames, extra material matters more than positional trivia.
    if rm + wm == 0:
        score = (wk - rk) * (KING_VALUE + 40) if player == WHITE else (rk - wk) * (KING_VALUE + 40)
    return score


def _move_order_key(m: Move) -> tuple[int, int, int]:
    return (len(m.captured) * 10 + int(m.promoted), m.captured and 1 or 0, m.path[-1] in CENTER_SQUARES)


class _Timeout(Exception):
    pass


class CheckersAI:
    def __init__(self, time_limit: float = 0.55, max_depth: int = 8):
        self.time_limit = time_limit
        self.max_depth = max_depth
        self.deadline = 0.0
        self.tt: dict[tuple, tuple[int, int, int]] = {}
        self.nodes = 0

    def best_move(self, game: CheckersGame) -> Move | None:
        moves = game.legal_moves()
        if not moves:
            return None
        if len(moves) == 1:
            return moves[0]
        self.deadline = time.perf_counter() + self.time_limit
        self.tt = {}
        self.nodes = 0
        moves.sort(key=_move_order_key, reverse=True)
        best = moves[0]
        for depth in range(1, self.max_depth + 1):
            try:
                current_best, _ = self._search_root(game, moves, depth)
                best = current_best
            except _Timeout:
                break
        return best

    def _search_root(self, game: CheckersGame, moves: list[Move], depth: int) -> tuple[Move, int]:
        best = moves[0]
        best_score = -10**9
        alpha, beta = -10**9, 10**9
        for m in moves:
            if time.perf_counter() > self.deadline:
                raise _Timeout()
            child = self._apply(game, m)
            score = -self._negamax(child, depth - 1, -beta, -alpha, 1)
            if score > best_score:
                best_score, best = score, m
            if score > alpha:
                alpha = score
        return best, best_score

    @staticmethod
    def _apply(game: CheckersGame, move: Move) -> CheckersGame:
        child = CheckersGame(
            board=game.board,
            turn=game.turn,
            winner=game.winner,
            halfmove_clock=game.halfmove_clock,
            ply=game.ply,
        )
        child.apply(move)
        return child

    def _negamax(self, game: CheckersGame, depth: int, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if (self.nodes & 255) == 0 and time.perf_counter() > self.deadline:
            raise _Timeout()
        if game.winner == "draw":
            return 0
        if game.winner:
            return -100000 + ply
        if depth <= 0:
            return evaluate(game.board, game.turn)

        key = (game.board, game.turn)
        entry = self.tt.get(key)
        if entry and entry[0] >= depth:
            _, flag, val = entry
            if flag == 0:
                return val
            if flag == 1 and val >= beta:
                return val
            if flag == -1 and val <= alpha:
                return val

        orig_alpha = alpha
        moves = game.legal_moves()
        moves.sort(key=_move_order_key, reverse=True)
        best = -10**9
        for m in moves:
            child = self._apply(game, m)
            score = -self._negamax(child, depth - 1, -beta, -alpha, ply + 1)
            if score > best:
                best = score
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break
        flag = 0 if orig_alpha < best < beta else (1 if best >= beta else -1)
        self.tt[key] = (depth, flag, best)
        return best


def choose_ai_move(game: CheckersGame, time_limit: float = 0.55) -> Move | None:
    """Pick a strong move; slight randomness among near-equal top moves for variety."""
    moves = game.legal_moves()
    if len(moves) <= 1:
        return moves[0] if moves else None
    ai = CheckersAI(time_limit=time_limit)
    best = ai.best_move(game)
    if best is None:
        return None
    # Avoid repetitive opening lines without weakening play.
    if game.ply < 6 and random.random() < 0.25:
        alt = [m for m in moves if _move_order_key(m) == _move_order_key(best) and m != best]
        if alt:
            return random.choice(alt)
    return best
