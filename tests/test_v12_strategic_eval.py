"""Check strategic evaluation properties with the compiled native candidate."""
import os
from pathlib import Path
import subprocess
import chess
import pytest
BIN=os.environ.get("GM12_BIN","build/gm1000")
pytestmark=pytest.mark.skipif(not Path(BIN).is_file(), reason="Native strategic build not available")
def evaluate(board):
    return int(subprocess.check_output([BIN,"--strategic-eval",board.fen()],text=True))
def test_initial_position():
    assert evaluate(chess.Board())==0
@pytest.mark.parametrize("fen",[
    "rnbqk2r/p1p2pp1/4pn1p/1p6/1bpP1B2/4P3/PP1N1PPP/RN1QKB1R w KQkq - 0 8",
    "8/4k3/8/3P4/8/4K3/8/8 w - - 0 1",
    "r4rk1/pp3ppp/2n5/3qp3/3P4/2P2N2/PP3PPP/R2Q1RK1 b - - 0 20",
])
def test_color_mirror(fen):
    b=chess.Board(fen)
    assert evaluate(b)==evaluate(b.mirror())
def test_passed_pawn_advancement():
    a=chess.Board("7k/8/8/8/3P4/8/8/K7 w - - 0 1")
    b=chess.Board("7k/8/3P4/8/8/8/8/K7 w - - 0 1")
    assert evaluate(b)>evaluate(a)
def test_side_to_move():
    a=chess.Board("7k/8/3P4/8/8/8/8/K7 w - - 0 1")
    b=a.copy()
    b.turn=not a.turn
    assert evaluate(a)==-evaluate(b)
