"""Skill 20 lab: isolate short-time changes and release-build effects."""
import argparse
import collections
import hashlib
import json
import pathlib
import time
import statistics
import chess
import chess.engine
import chess.pgn

def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()

def play(candidate, opponent, arm, opening, own_color, skill):
    board = chess.Board(opening["fen"])
    game = chess.pgn.Game()
    game.setup(board)
    game.headers.update(Event="GM1000 SF19 Skill20 Lab", Round=str(opening["id"]),
                        White=arm if own_color else f"Stockfish19-Skill{skill}",
                        Black=f"Stockfish19-Skill{skill}" if own_color else arm)
    node=game
    timing=[]
    marker=object()
    reason="max-ply"
    result="*"
    try:
        with chess.engine.SimpleEngine.popen_uci(candidate,timeout=5) as own, \
             chess.engine.SimpleEngine.popen_uci(opponent,timeout=5) as sf:
            assert sf.id["name"].startswith("Stockfish 19"),sf.id
            assert own.id["name"].startswith("GM-1000 SF19-derived"), own.id
            own.configure({"Threads":1,"Hash":16,"Skill Level":20,"UCI_LimitStrength":False,
                           "GM Draw Margin":0,"GM Root Lines":1,
                           "GM Aspiration Extra":12 if arm=="WIDE" else 0,
                           "GM Retry Cap":1 if arm=="RETRY" else 0})
            sf.configure({"Threads":1,"Hash":16,"Skill Level":skill,"UCI_LimitStrength":False})
            for _ in range(600):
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
    row={"skill":skill,"arm":arm,"opening":opening["id"],"color":"white" if own_color else "black",
         "result":result,"reason":reason,"plies":len(timing),
         "classification":"win" if result==won else "loss" if result==lost
         else "draw" if result=="1/2-1/2" else "incomplete","timing":timing}
    return game,row

ARMS=("BASE","WIDE","RETRY","RELEASE")
LEVELS=(20,)
OPENINGS=pathlib.Path("build/skill20-openings.json")

def shard(args):
    out=pathlib.Path("reports/skill20-lab")/str(args.skill)/str(args.shard)
    out.mkdir(parents=True,exist_ok=True)
    openings=json.loads(OPENINGS.read_text())["openings"]
    assert len(openings)==50 and {x["id"] for x in openings}==set(range(50))
    rows=[]
    with (out/"games.pgn").open("w") as pgn:
        for op in openings[args.shard*10:args.shard*10+10]:
            for color in (chess.WHITE,chess.BLACK):
                offset=(op["id"]+int(color))%len(ARMS)
                arms=ARMS[offset:]+ARMS[:offset]
                for arm in arms:
                    game,row=play(args.candidate,args.release if arm=="RELEASE" else args.stockfish,arm,op,color,args.skill)
                    print(game,file=pgn,end="\n\n")
                    pgn.flush()
                    rows.append(row)
                    (out/"results.json").write_text(json.dumps(rows,indent=2))
                    print({k:v for k,v in row.items() if k!="timing"},flush=True)
    (out/"provenance.json").write_text(json.dumps({
        "candidate":sha(args.candidate),"opponent":sha(args.stockfish),"release":sha(args.release),
        "movetime_seconds":0.2,"threads":1,"hash_mb":16,"skill":args.skill,
        "shard":args.shard,"opening_sha256":sha(OPENINGS),
        "PGN":sha(out/"games.pgn")},indent=2))

def summary(rows):
    c=collections.Counter(r["classification"] for r in rows)
    times=[m["ms"] for r in rows for m in r["timing"] if m["side"]=="own"]
    opp_times=[m["ms"] for r in rows for m in r["timing"] if m["side"]=="opponent"]
    depths=[m["depth"] for r in rows for m in r["timing"]
            if m["side"]=="own" and m["depth"] is not None]
    return dict(scheduled=100,wins=c["win"],draws=c["draw"],losses=c["loss"],
                incomplete_or_missing=100-c["win"]-c["draw"]-c["loss"],
                actual_win_rate=c["win"]/100,score=(c["win"]+0.5*c["draw"])/100,
                white_wins=sum(r["color"]=="white" and r["classification"]=="win" for r in rows),
                black_wins=sum(r["color"]=="black" and r["classification"]=="win" for r in rows),
                median_own_wall_ms=statistics.median(times) if times else None,
                median_opponent_wall_ms=statistics.median(opp_times) if opp_times else None,
                own_moves_over_250ms=sum(x>250 for x in times),
                opponent_moves_over_250ms=sum(x>250 for x in opp_times),
                median_own_depth=statistics.median(depths) if depths else None)

def aggregate(args):
    root=pathlib.Path(args.input)
    rows=[]
    candidates=set()
    opponents=set()
    releases=set()
    opening_hashes=set()
    opening_files=list(root.rglob("skill20-openings.json"))
    assert opening_files,"Opening artifacts missing"
    assert len({sha(p) for p in opening_files})==1
    opening_map={x["id"]:chess.Board(x["fen"]) for x in json.loads(opening_files[0].read_text())["openings"]}
    assert len(opening_map)==50
    for path in sorted(root.rglob("results.json")):
        prov=json.loads(path.with_name("provenance.json").read_text())
        candidates.add(prov["candidate"]); opponents.add(prov["opponent"]); releases.add(prov["release"])
        opening_hashes.add(prov["opening_sha256"])
        assert prov["movetime_seconds"]==0.2 and prov["threads"]==1 and prov["hash_mb"]==16
        assert sha(path.with_name("games.pgn"))==prov["PGN"]
        shard_rows=json.loads(path.read_text())
        with path.with_name("games.pgn").open() as stream:
            for row in shard_rows:
                game=chess.pgn.read_game(stream)
                assert game and not game.errors
                assert row["skill"]==prov["skill"] and row["arm"] in ARMS
                assert row["color"] in ("white","black")
                assert row["opening"]//10==prov["shard"]
                assert game.board().fen()==opening_map[row["opening"]].fen()
                board=game.end().board()
                outcome=board.outcome(claim_draw=True)
                actual=outcome.result() if outcome else "*"
                assert actual==row["result"]==game.headers["Result"]
                assert game.headers["Round"]==str(row["opening"])
                white=row["color"]=="white"
                assert game.headers["White" if white else "Black"]==row["arm"]
                assert game.headers["Black" if white else "White"]==f'Stockfish19-Skill{row["skill"]}'
                win="1-0" if white else "0-1"
                loss="0-1" if white else "1-0"
                expected="win" if actual==win else "loss" if actual==loss else "draw" if actual=="1/2-1/2" else "incomplete"
                assert expected==row["classification"]
                assert row["plies"]==sum(1 for _ in game.mainline_moves())
            assert chess.pgn.read_game(stream) is None
        rows.extend(shard_rows)
    assert len(candidates)==len(opponents)==len(releases)==len(opening_hashes)==1
    assert opening_hashes=={sha(opening_files[0])}
    assert len({(r["skill"],r["arm"],r["opening"],r["color"]) for r in rows})==len(rows)
    report={"expected_games":400,"reported_games":len(rows),"candidate_sha256":next(iter(candidates)),
            "opponent_sha256":next(iter(opponents)),"release_sha256":next(iter(releases)),"openings_sha256":next(iter(opening_hashes)),
            "levels":{str(level):{arm:summary([r for r in rows if r["skill"]==level and r["arm"]==arm])
                                   for arm in ARMS} for level in LEVELS},
            "limitations":["Same 50 FENs across levels; from prior self-play source games.",
                           "Nominal 200 ms UCI movetime, not strict time forfeits.",
                           "BASE/WIDE/RETRY play a matched PGO-built upstream opponent; RELEASE uses the official release binary.",
                           "Incomplete or missing games never count as wins."]}
    pathlib.Path("skill20-lab-final.json").write_text(json.dumps(report,indent=2))
    print("Skill | BASE | WIDE | RETRY | RELEASE (W/D/L/incomplete)")
    for level,arms in report["levels"].items():
        print(level," | ".join("/".join(str(arms[a][k]) for k in ("wins","draws","losses","incomplete_or_missing")) for a in ARMS))
    assert len(rows)==400
    assert all(r["classification"]!="incomplete" for r in rows)

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="action",required=True)
    s=sub.add_parser("play")
    s.add_argument("--skill",type=int,choices=LEVELS,required=True)
    s.add_argument("--shard",type=int,choices=range(5),required=True)
    s.add_argument("--candidate",required=True)
    s.add_argument("--stockfish",required=True)
    s.add_argument("--release",required=True)
    a=sub.add_parser("aggregate")
    a.add_argument("--input",required=True)
    args=p.parse_args()
    if args.action=="play": shard(args)
    else: aggregate(args)
if __name__=="__main__":
    main()
