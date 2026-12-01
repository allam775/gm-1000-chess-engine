"""Freeze 50 fresh FENs, excluding prior audit positions and color mirrors."""
import json
import pathlib
import random
import chess
import chess.pgn
from scripts import sf19_all_skills_openings as previous

def canonical(board):
    def k(b): return " ".join(b.fen(en_passant="legal").split()[:4])
    return min(k(board),k(board.mirror()))

def main():
    old=json.loads(pathlib.Path("data/v11_audit_openings.json").read_text())["openings"]
    seen={canonical(chess.Board(x["fen"])) for x in old}
    previous.main()
    prior=json.loads(pathlib.Path("build/all-skills-openings.json").read_text())["openings"]
    prior+=json.loads(pathlib.Path("build/derived-openings.json").read_text())["openings"]
    seen.update(canonical(chess.Board(x["fen"])) for x in prior)
    candidates=[]
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as f:
        while True:
            game=chess.pgn.read_game(f)
            if game is None: break
            if game.errors: continue
            for ply,node in enumerate(game.mainline(),1):
                if ply not in (8,10,12): continue
                b=node.board()
                if b.is_check() or b.is_game_over(): continue
                candidates.append(b.fen())
    random.Random(1122026).shuffle(candidates)
    selected=[]
    for fen in candidates:
        board=chess.Board(fen)
        k=canonical(board)
        if k in seen: continue
        seen.add(k)
        selected.append({"id":len(selected),"fen":fen})
        if len(selected)==50: break
    assert len(selected)==50
    pathlib.Path("build").mkdir(exist_ok=True)
    pathlib.Path("build/skill20-openings.json").write_text(json.dumps({"openings":selected},indent=2))
if __name__=="__main__": main()
