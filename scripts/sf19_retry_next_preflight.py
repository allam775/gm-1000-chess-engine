"""Pre-tournament diagnostics: legal moves, fixed-depth default equivalence,
short-time evaluation regret and throughput. No games, no promotion claim.
"""
import argparse
import collections
import hashlib
import json
import pathlib
import statistics
import time
import chess
import chess.engine
import chess.pgn
import random

CONFIGS={
    "BASE":{"GM Retry Cap":0},
    "RETRY":{"GM Retry Cap":1},
    "ADAPT":{"GM Retry Cap":1,"GM Adaptive Window":1},
    "RECOVERY":{"GM Retry Cap":1,"GM Retry Recovery":1},
    "ROOT_LMR":{"GM Retry Cap":1,"GM Root LMR Relief":512},
    "COMBINED":{"GM Retry Cap":1,"GM Adaptive Window":1,"GM Retry Recovery":1,"GM Root LMR Relief":512},
}
DEFAULT={"Threads":1,"Hash":16,"Skill Level":20,"UCI_LimitStrength":False}
EXTRA={"GM Draw Margin":0,"GM Root Lines":1,"GM Aspiration Extra":0,
       "GM Retry Cap":0,"GM Adaptive Window":0,"GM Retry Recovery":0,"GM Root LMR Relief":0}
OUT=pathlib.Path("reports/retry-next")
def digest(path): return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()

def suite():
    rng=random.Random(20261201)
    groups={"opening":[],"middlegame":[],"endgame":[]}
    seen=set()
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as stream:
        while True:
            game=chess.pgn.read_game(stream)
            if game is None:break
            if game.errors:continue
            for i,node in enumerate(game.mainline(),1):
                if i%6:continue
                b=node.board()
                if b.is_game_over() or b.is_check() or b.legal_moves.count()<2:continue
                k=" ".join(b.fen().split()[:4])
                if k in seen:continue
                seen.add(k)
                n=len(b.piece_map())
                phase="opening" if i<=18 else "endgame" if n<=10 else "middlegame"
                if phase=="endgame" and (b.has_insufficient_material(chess.WHITE) and b.has_insufficient_material(chess.BLACK)):continue
                groups[phase].append(b.fen())
    rows=[]
    for phase,positions in groups.items():
        rng.shuffle(positions)
        assert len(positions)>=24
        rows.extend({"phase":phase,"fen":fen} for fen in positions[:24])
    return rows

def analyse(engine,b,limit,**kwargs):
    start=time.monotonic()
    info=engine.analyse(b,limit,game=object(),**kwargs)
    assert info.get("pv") and info["pv"][0] in b.legal_moves
    return {"move":info["pv"][0].uci(),"cp":info["score"].pov(b.turn).score(mate_score=10000),
            "nodes":info.get("nodes"),"depth":info.get("depth"),"wall_ms":(time.monotonic()-start)*1000}

def run(args):
    rows=suite()
    OUT.mkdir(parents=True,exist_ok=True)
    out=[]
    with chess.engine.SimpleEngine.popen_uci(args.candidate,timeout=20) as own, \
         chess.engine.SimpleEngine.popen_uci(args.reference,timeout=20) as sf:
        assert own.id["name"].startswith("GM-1000 SF19-derived")
        assert sf.id["name"].startswith("Stockfish 19")
        sf.configure(DEFAULT)
        own.configure({**DEFAULT,**EXTRA})
        # No-time-limit depth tests: all experimental flags should be inert.
        checks=[]
        for row in rows[::9]:
            b=chess.Board(row["fen"])
            own.configure(EXTRA)
            a=analyse(own,b,chess.engine.Limit(depth=9))
            own.configure({**EXTRA,**CONFIGS["COMBINED"]})
            c=analyse(own,b,chess.engine.Limit(depth=9))
            equal=all(a[k]==c[k] for k in ("move","cp","nodes","depth"))
            checks.append({"fen":row["fen"],"equal":equal,"default":a,"enabled":c})
        assert all(x["equal"] for x in checks),"Flags altered non-movetime search"
        for i,row in enumerate(rows):
            b=chess.Board(row["fen"])
            teacher=analyse(sf,b,chess.engine.Limit(nodes=1000000))
            forced={}
            configurations=list(CONFIGS)
            offset=i%len(configurations)
            configurations=configurations[offset:]+configurations[:offset]
            for name in configurations:
                own.configure({**EXTRA,**CONFIGS[name]})
                result=analyse(own,b,chess.engine.Limit(time=0.2))
                move=result["move"]
                if move not in forced:
                    forced[move]=analyse(sf,b,chess.engine.Limit(nodes=1000000),
                                         root_moves=[chess.Move.from_uci(move)])["cp"]
                result.update(row,config=name,teacher_cp=teacher["cp"],forced_cp=forced[move],
                              regret=max(0,teacher["cp"]-forced[move]),
                              teacher_best_move=teacher["move"])
                out.append(result)
            print("position",i+1,"/",len(rows),row["phase"],flush=True)
    report={"positions":len(rows),"fixed_depth_equivalence":len(checks),"candidate_sha256":digest(args.candidate),
            "reference_sha256":digest(args.reference),"configs":{},"limitations":[
            "Position diagnostics only, not evidence of match-strength superiority.",
            "Source PGNs are reused; these positions are a development suite, not a blind holdout.",
            "Teacher searches at fixed nodes can disagree with themselves; mate values distort cp differences.",
            "200ms UCI budget is nominal; overhead recorded separately."]}
    for name in CONFIGS:
        group=[r for r in out if r["config"]==name]
        quiet=[r for r in group if abs(r["teacher_cp"])<800 and abs(r["forced_cp"])<800]
        report["configs"][name]={"positions":len(group),
            "mean_regret_cp_non_decisive":statistics.mean(r["regret"] for r in quiet) if quiet else None,
            "large_regret_non_decisive":sum(r["regret"]>=100 for r in quiet),
            "non_decisive_samples":len(quiet),
            "teacher_move_agreement":sum(r["move"]==r["teacher_best_move"] for r in group),
            "median_nodes":statistics.median(r["nodes"] for r in group),
            "median_depth":statistics.median(r["depth"] for r in group),
            "median_wall_ms":statistics.median(r["wall_ms"] for r in group),
            "wall_over_250ms":sum(r["wall_ms"]>250 for r in group),
            "by_phase":{phase:{"positions":len(g),"median_depth":statistics.median(x["depth"] for x in g),
                    "median_nodes":statistics.median(x["nodes"] for x in g)}
                for phase in ("opening","middlegame","endgame")
                for g in [[r for r in group if r["phase"]==phase]]}}
    (OUT/"positions.json").write_text(json.dumps(out,indent=2))
    (OUT/"equivalence.json").write_text(json.dumps(checks,indent=2))
    (OUT/"report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--candidate",required=True)
    p.add_argument("--reference",required=True)
    run(p.parse_args())
