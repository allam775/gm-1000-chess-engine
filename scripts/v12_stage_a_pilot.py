"""Stage A pilot only. Count actual board wins, not adjudicated evaluations."""
import argparse
import hashlib
import json
import pathlib
import time
import chess
import chess.engine
import chess.pgn

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--shard", type=int, choices=range(5), required=True)
    p.add_argument("--engine", required=True)
    p.add_argument("--stockfish", required=True)
    args = p.parse_args()
    out = pathlib.Path("reports/v12") / str(args.shard)
    out.mkdir(parents=True, exist_ok=True)
    openings = json.loads(pathlib.Path("data/v11_audit_openings.json").read_text())["openings"]
    fen = openings[args.shard]["fen"]
    rows = []
    with open(out/"games.pgn", "w") as pg:
        for own_color in (chess.WHITE, chess.BLACK):
            board = chess.Board(fen)
            game = chess.pgn.Game()
            game.setup(board)
            game.headers.update(Event="GM1000 v0.12 Stage A pilot", White="GM1000" if own_color else "Stockfish19-Skill5",
                                Black="Stockfish19-Skill5" if own_color else "GM1000")
            node = game
            marker = object()
            timing = []
            reason = "max-ply"
            result = "*"
            try:
                with chess.engine.SimpleEngine.popen_uci(args.engine, timeout=5) as own, chess.engine.SimpleEngine.popen_uci(args.stockfish, timeout=5) as sf:
                    assert sf.id["name"].startswith("Stockfish 19"), sf.id
                    sf.configure({"Threads":1,"Hash":16,"Skill Level":5,"UCI_LimitStrength":False})
                    for _ in range(400):
                        outcome = board.outcome(claim_draw=True)
                        if outcome is not None:
                            result = outcome.result()
                            reason = outcome.termination.name
                            break
                        engine = own if board.turn == own_color else sf
                        start = time.monotonic()
                        play = engine.play(board, chess.engine.Limit(time=0.2), game=marker)
                        timing.append({"side":"own" if board.turn==own_color else "opponent",
                                       "wall_ms":round(1000*(time.monotonic()-start),2)})
                        if play.move not in board.legal_moves:
                            raise RuntimeError("illegal move")
                        node = node.add_variation(play.move)
                        board.push(play.move)
                    outcome = board.outcome(claim_draw=True)
                    if outcome is not None:
                        result = outcome.result()
                        reason = outcome.termination.name
            except Exception as exc:
                reason = "engine-error: " + str(exc)
            game.headers["Result"] = result
            print(game, file=pg, end="\n\n")
            pg.flush()
            own_win = "1-0" if own_color else "0-1"
            own_loss = "0-1" if own_color else "1-0"
            row = {"color":"white" if own_color else "black","result":result,
                   "classification":"win" if result==own_win else "loss" if result==own_loss else "draw" if result=="1/2-1/2" else "incomplete",
                   "reason":reason,"plies":len(timing),"timing":timing}
            rows.append(row)
            (out/"results.json").write_text(json.dumps(rows,indent=2))
            print({k:v for k,v in row.items() if k!="timing"},flush=True)
    (out/"provenance.json").write_text(json.dumps({
        "candidate_sha256":hashlib.sha256(pathlib.Path(args.engine).read_bytes()).hexdigest(),
        "opponent_sha256":hashlib.sha256(pathlib.Path(args.stockfish).read_bytes()).hexdigest(),
        "seconds_per_move":0.2,"skill":5,"threads":1},indent=2))

if __name__=="__main__":
    main()
