"""Matched three-arm ablation: frozen Stage B, cache-only, history-only."""
import argparse
import collections
import hashlib
import json
import pathlib
import time
import chess
import chess.engine
import chess.pgn

def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()

def play(candidate, opponent, arm, opening, own_color):
    board = chess.Board(opening["fen"])
    game = chess.pgn.Game()
    game.setup(board)
    game.headers.update(Event="GM1000 strategic A/B", Round=str(opening["id"]),
                        White=arm if own_color else "Stockfish19-Skill5",
                        Black="Stockfish19-Skill5" if own_color else arm)
    node=game
    timing=[]
    marker=object()
    reason="max-ply"
    result="*"
    try:
        with chess.engine.SimpleEngine.popen_uci(candidate,timeout=5) as own, \
             chess.engine.SimpleEngine.popen_uci(opponent,timeout=5) as sf:
            assert sf.id["name"].startswith("Stockfish 19"),sf.id
            sf.configure({"Threads":1,"Hash":16,"Skill Level":5,"UCI_LimitStrength":False})
            for _ in range(400):
                outcome=board.outcome(claim_draw=True)
                if outcome is not None:
                    break
                is_own=board.turn==own_color
                engine=own if is_own else sf
                start=time.monotonic()
                p=engine.play(board,chess.engine.Limit(time=0.2),game=marker,
                              info=chess.engine.INFO_BASIC)
                if p.move not in board.legal_moves:
                    raise ValueError("illegal engine move")
                timing.append({"side":"own" if is_own else "opponent",
                               "ms":round((time.monotonic()-start)*1000,2),
                               "depth":p.info.get("depth"),"nodes":p.info.get("nodes")})
                node=node.add_variation(p.move)
                board.push(p.move)
            outcome=board.outcome(claim_draw=True)
            if outcome is not None:
                reason=outcome.termination.name
                result=outcome.result()
    except Exception as exc:
        reason="engine-error: "+repr(exc)
    game.headers["Result"]=result
    won="1-0" if own_color else "0-1"
    lost="0-1" if own_color else "1-0"
    row={"arm":arm,"opening":opening["id"],"color":"white" if own_color else "black",
         "result":result,"reason":reason,"plies":len(timing),
         "classification":"win" if result==won else "loss" if result==lost
         else "draw" if result=="1/2-1/2" else "incomplete","timing":timing}
    return game,row

def shard(args):
    out=pathlib.Path("reports/v12ablation")/str(args.shard)
    out.mkdir(parents=True,exist_ok=True)
    openings=json.loads(pathlib.Path("data/v11_audit_openings.json").read_text())["openings"]
    assert len(openings)==50 and len({x["id"] for x in openings})==50
    rows=[]
    with (out/"games.pgn").open("w") as pgn:
        for op in openings[args.shard*5:args.shard*5+5]:
            for color in (chess.WHITE,chess.BLACK):
                # Alternate the arm order to reduce systematic machine drift.
                arms=[("B",args.baseline),("CACHE",args.cache),("HISTORY",args.history)]
                rotation=(op["id"]+int(color))%3
                arms=arms[rotation:]+arms[:rotation]
                if (op["id"]//3+int(color))%2:
                    arms.reverse()
                for name,exe in arms:
                    game,row=play(exe,args.stockfish,name,op,color)
                    print(game,file=pgn,end="\n\n")
                    pgn.flush()
                    rows.append(row)
                    (out/"results.json").write_text(json.dumps(rows,indent=2))
                    print({k:v for k,v in row.items() if k!="timing"},flush=True)
    (out/"provenance.json").write_text(json.dumps({
        "B":sha(args.baseline),"CACHE":sha(args.cache),"HISTORY":sha(args.history),"opponent":sha(args.stockfish),
        "movetime_seconds":0.2,"threads":1,"skill":5,"PGN":sha(out/"games.pgn")},indent=2))

def summary(rows):
    c=collections.Counter(r["classification"] for r in rows)
    return dict(scheduled=len(rows),wins=c["win"],draws=c["draw"],losses=c["loss"],
                incomplete=c["incomplete"],actual_win_rate=c["win"]/max(1,len(rows)))

def aggregate(args):
    root=pathlib.Path(args.input)
    rows=[]
    opponent_hashes=set()
    for path in sorted(root.rglob("results.json")):
        prov=json.loads(path.with_name("provenance.json").read_text())
        opponent_hashes.add(prov["opponent"])
        assert sha(path.with_name("games.pgn"))==prov["PGN"]
        shard_rows=json.loads(path.read_text())
        with path.with_name("games.pgn").open() as stream:
            for row in shard_rows:
                game=chess.pgn.read_game(stream)
                assert game and not game.errors
                board=game.end().board()
                outcome=board.outcome(claim_draw=True)
                actual=outcome.result() if outcome else "*"
                assert actual==row["result"]==game.headers["Result"]
                assert game.headers["Round"]==str(row["opening"])
                assert game.headers["White" if row["color"]=="white" else "Black"]==row["arm"]
            assert chess.pgn.read_game(stream) is None
        rows.extend(shard_rows)
    assert len(opponent_hashes)==1
    assert {r["arm"] for r in rows}=={"B","CACHE","HISTORY"}
    assert len(rows)==300
    assert len({(r["arm"],r["opening"],r["color"]) for r in rows})==300
    report={}
    for arm in ("B","CACHE","HISTORY"):
        arm_rows=[r for r in rows if r["arm"]==arm]
        report[arm]={"all":summary(arm_rows),
                     "non_pilot":summary([r for r in arm_rows if r["opening"]>=5]),
                     "white":summary([r for r in arm_rows if r["color"]=="white"]),
                     "black":summary([r for r in arm_rows if r["color"]=="black"])}
    pathlib.Path("v12ablation-final.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
    assert all(r["classification"]!="incomplete" for r in rows)

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="action",required=True)
    s=sub.add_parser("play")
    s.add_argument("--shard",type=int,choices=range(10),required=True)
    s.add_argument("--baseline",required=True)
    s.add_argument("--cache",required=True)
    s.add_argument("--history",required=True)
    s.add_argument("--stockfish",required=True)
    a=sub.add_parser("aggregate")
    a.add_argument("--input",required=True)
    args=p.parse_args()
    if args.action=="play": shard(args)
    else: aggregate(args)
if __name__=="__main__":
    main()
