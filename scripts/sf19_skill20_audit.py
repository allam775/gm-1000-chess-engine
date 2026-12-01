"""Audit exact prior FULL Skill20 loss/draw PGNs and matched telemetry.
Teacher uses fixed 100k nodes for each unrestricted/forced move analysis.
This is a diagnostic estimate, not an oracle or proof of cause.
"""
import argparse
import collections
import hashlib
import json
import pathlib
import statistics
import chess
import chess.engine
import chess.pgn

def median(x):
    return statistics.median(x) if x else None

def evaluate(sf, board, color, move=None):
    kw={} if move is None else {"root_moves":[move]}
    info=sf.analyse(board,chess.engine.Limit(nodes=100000),game=object(),**kw)
    return info["score"].pov(color).score(mate_score=10000)

def audit(args):
    path=next(pathlib.Path(args.input).rglob("results.json"))
    rows=json.loads(path.read_text())
    prov=json.loads(path.with_name("provenance.json").read_text())
    assert prov["skill"]==20 and prov["shard"]==args.shard
    assert hashlib.sha256(path.with_name("games.pgn").read_bytes()).hexdigest()==prov["PGN"]
    output=[]
    with chess.engine.SimpleEngine.popen_uci(args.stockfish,timeout=10) as sf, path.with_name("games.pgn").open() as stream:
        assert sf.id["name"].startswith("Stockfish 19")
        sf.configure({"Threads":1,"Hash":16,"Skill Level":20,"UCI_LimitStrength":False})
        for row in rows:
            game=chess.pgn.read_game(stream)
            assert game and not game.errors
            assert game.headers["Result"]==row["result"]
            if row["arm"]!="FULL":continue
            own=chess.WHITE if row["color"]=="white" else chess.BLACK
            moves=list(game.mainline_moves())
            assert len(moves)==row["plies"]
            own_t=[m for m in row["timing"] if m["side"]=="own"]
            opp_t=[m for m in row["timing"] if m["side"]=="opponent"]
            record={k:row[k] for k in ("opening","color","classification","reason","plies")}
            for label,t in (("own",own_t),("opp",opp_t)):
                record[label+"_median_nodes"]=median([m["nodes"] for m in t if m["nodes"] is not None])
                record[label+"_median_depth"]=median([m["depth"] for m in t if m["depth"] is not None])
                record[label+"_median_ms"]=median([m["ms"] for m in t])
            record["samples"]=[]
            b=game.board()
            own_ply=0
            for ply,m in enumerate(moves):
                if b.turn==own:
                    own_ply+=1
                    # Every own move in losses, every fourth in draws. Wins
                    # are telemetry controls only; no teacher claims for wins.
                    sample=row["classification"]=="loss" or (row["classification"]=="draw" and own_ply%4==1)
                    if sample and b.legal_moves.count()>1:
                        best=evaluate(sf,b,own)
                        played=evaluate(sf,b,own,m)
                        record["samples"].append({"ply":ply,"fen":b.fen(),"move":m.uci(),
                                                   "best_cp":best,"played_cp":played,
                                                   "regret_cp":max(0,best-played),
                                                   "pieces":len(b.piece_map()),"fullmove":b.fullmove_number})
                b.push(m)
            outcome=b.outcome(claim_draw=True)
            assert outcome and outcome.result()==row["result"]
            output.append(record)
            print({k:v for k,v in record.items() if k!="samples"},flush=True)
    out=pathlib.Path("reports/skill20-audit")
    out.mkdir(parents=True,exist_ok=True)
    (out/f"audit-{args.shard}.json").write_text(json.dumps(output,indent=2))

def aggregate(args):
    files=list(pathlib.Path(args.input).rglob("audit-*.json"))
    assert len(files)==5
    rows=[r for f in files for r in json.loads(f.read_text())]
    assert len(rows)==100 and len({(r["opening"],r["color"]) for r in rows})==100
    counts=collections.Counter(r["classification"] for r in rows)
    assert counts=={"win":9,"draw":77,"loss":14}
    report={"counts":dict(counts),"by_outcome":{},"losses":[]}
    for kind in ("win","draw","loss"):
        group=[r for r in rows if r["classification"]==kind]
        samples=[s for r in group for s in r["samples"]]
        report["by_outcome"][kind]={
            "games":len(group),"reasons":dict(collections.Counter(r["reason"] for r in group)),
            "median_plies":median([r["plies"] for r in group]),
            "teacher_samples":len(samples),
            "median_regret_cp":median([s["regret_cp"] for s in samples]),
            "samples_regret_ge_100":sum(s["regret_cp"]>=100 for s in samples),
            "samples_with_advantage_ge_100":sum(s["best_cp"]>=100 for s in samples),
            "samples_advantage_missed":sum(s["best_cp"]>=100 and s["played_cp"]<50 for s in samples)}
        for k in ("own_median_nodes","opp_median_nodes","own_median_depth","opp_median_depth","own_median_ms","opp_median_ms"):
            report["by_outcome"][kind][k]=median([r[k] for r in group if r[k] is not None])
    for r in rows:
        if r["classification"]=="loss":
            worst=max(r["samples"],key=lambda s:s["regret_cp"],default=None)
            report["losses"].append({"opening":r["opening"],"color":r["color"],"worst_sample":worst})
    report["limitations"]=["Teacher depth is variable under 100k-node budget; scores are estimates, not ground truth.",
                           "Only every fourth own move in draws is sampled. Original game search scores were not saved.",
                           "Terminal score regret can be noisy; a high regret sample is not necessarily the cause of loss."]
    pathlib.Path("skill20-audit-final.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("audit");a.add_argument("--input",required=True);a.add_argument("--shard",type=int,required=True);a.add_argument("--stockfish",required=True)
    b=sub.add_parser("aggregate");b.add_argument("--input",required=True)
    args=p.parse_args()
    (audit if args.action=="audit" else aggregate)(args)
if __name__=="__main__":main()
