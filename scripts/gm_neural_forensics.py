"""Audit every prior neural loss plus matched decision data. No causal claims from teacher alone."""
import argparse,collections,json,pathlib,statistics,hashlib,math
import chess,chess.engine,chess.pgn
from scripts import sf19_guarded_preflight as g
from scripts import sf19_personality_audit as p
from scripts.gm_neural_integration_test import CONFIGS
OUT=pathlib.Path("reports/neural-forensics")
def collect(root):
    rows=[];seen=set();losses=[]
    for f in sorted(pathlib.Path(root).rglob("provenance.json")):
        pr=json.loads(f.read_text())
        assert hashlib.sha256(f.with_name("games.pgn").read_bytes()).hexdigest()==pr["pgn_sha256"]
        a=json.loads(f.with_name("results.json").read_text())
        assert len(a)==4
        with f.with_name("games.pgn").open() as pg:
            for r in a:
                game=chess.pgn.read_game(pg);assert game and not game.errors and game.headers["Result"]==r["result"]
                k=(r["mode"],r["arm"],r["opening"],r["color"]);assert k not in seen;seen.add(k)
                outcome=game.end().board().outcome(claim_draw=True)
                assert outcome and outcome.result()==r["result"],(k,r["reason"])
                expected="win" if r["result"]==("1-0" if r["color"]=="white" else "0-1") else "draw" if r["result"]=="1/2-1/2" else "loss"
                assert r["classification"]==expected
                assert len(r["timing"])==sum(1 for _ in game.mainline_moves())
                rows.append(r)
                if expected=="loss":losses.append((r,str(game)))
            assert chess.pgn.read_game(pg) is None
    assert len(rows)==240 and len(losses)==14
    return rows,losses
def diagnostic(root):
    rows=[r for f in pathlib.Path(root).rglob("diag-*.json") for r in json.loads(f.read_text())]
    assert sorted(r["id"] for r in rows)==list(range(120))
    out={}
    for mode in ("nodes","time"):
        out[mode]={}
        for arm in ("END50","END100","MID50"):
            vals=[];by_phase=collections.defaultdict(list)
            for r in rows:
                a,b=r["results"][mode]["OFF"],r["results"][mode][arm]
                s,t=r["teacher"][a["move"]],r["teacher"][b["move"]]
                if s["cp"] is None or t["cp"] is None:continue
                d=t["cp"]-s["cp"];v={"id":r["id"],"fen":r["fen"],"phase":r["phase"],"delta":d,"off":a["move"],"on":b["move"],"off_cp":s["cp"],"on_cp":t["cp"]}
                vals.append(v);by_phase[r["phase"]].append(d)
            z=sorted(vals,key=lambda x:x["delta"])
            out[mode][arm]={"n":len(z),"mean":statistics.mean(x["delta"] for x in z),"median":statistics.median(x["delta"] for x in z),"mean_without_worst_one":statistics.mean(x["delta"] for x in z[1:]),"mean_without_worst_three":statistics.mean(x["delta"] for x in z[3:]),"winsorized_100_mean":statistics.mean(max(-100,min(100,x["delta"])) for x in z),"by_phase":{k:{"n":len(v),"mean":statistics.mean(v),"median":statistics.median(v)} for k,v in by_phase.items()},"worst":z[:5]}
    return out
def prepare(pilot,diag):
    OUT.mkdir(parents=True,exist_ok=True)
    rows,losses=collect(pilot);summary={}
    for r in rows:
        k=r["mode"]+":"+r["arm"]+":"+r["classification"];summary.setdefault(k,[]).append(r)
    metrics={}
    for k,a in summary.items():
        sides={s:[t for r in a for t in r["timing"] if t["side"]==s] for s in ("own","opponent")}
        metrics[k]={"games":len(a),"median_plies":statistics.median(len(r["timing"]) for r in a),"reasons":dict(collections.Counter(r["reason"] for r in a))}
        for s,v in sides.items():
            metrics[k][s]={"median_nodes":statistics.median(x["nodes"] for x in v if x["nodes"] is not None),"median_depth":statistics.median(x["depth"] for x in v if x["depth"] is not None),"median_elapsed_ms":statistics.median(x["elapsed"] for x in v)*1000}
    report={"games":240,"losses":14,"telemetry":metrics,"diagnostics":diagnostic(diag),"limitations":["Prior results reused; mean sensitivity to outliers reported.","Teacher from same Stockfish family. Lower score on a move is not proof it caused loss."]} 
    (OUT/"prior-audit.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    for i,(r,pg) in enumerate(losses):
        (OUT/f"loss-{i}.json").write_text(json.dumps({"id":i,"row":r,"pgn":pg}))
def analyze_loss(root,i):
    import io
    obj=json.loads((pathlib.Path(root)/f"loss-{i}.json").read_text());r=obj["row"];game=chess.pgn.read_game(io.StringIO(obj["pgn"]));assert game and not game.errors
    own=r["color"]=="white";b=game.board();rows=[]
    with g.open_e(p.P/"upstream-pgo") as t:
        g.setup(t)
        for j,m in enumerate(game.mainline_moves()):
            if b.turn==own:
                lim=chess.engine.Limit(nodes=1000000)
                best=p.analyze(t,b,lim)
                forced=best if best["move"]==m.uci() else p.analyze(t,b,lim,[m])
                cp1,cp2=best["cp"],forced["cp"]
                row={"ply":j,"fen":b.fen(),"played":m.uci(),"best":best["move"],"best_cp":cp1,"played_cp":cp2,"best_mate":best["mate"],"played_mate":forced["mate"],"regret_cp":None if cp1 is None or cp2 is None else cp1-cp2,"pieces":len(b.piece_map()),"rule50":b.halfmove_clock}
                rows.append(row)
            b.push(m)
    assert rows
    res={"id":i,"arm":r["arm"],"mode":r["mode"],"opening":r["opening"],"color":r["color"],"moves":rows}
    OUT.mkdir(parents=True,exist_ok=True);(OUT/f"analyzed-{i}.json").write_text(json.dumps(res))
    print("loss",i,"moves",len(rows),flush=True)
def aggregate(root):
    rows=[json.loads(f.read_text()) for f in pathlib.Path(root).rglob("analyzed-*.json")]
    assert sorted(r["id"] for r in rows)==list(range(14))
    report={"losses":14,"positions":sum(len(r["moves"]) for r in rows),"games":[],"limitations":["Forced and unrestricted searches at 1m nodes; approximate diagnostics, not causal counterfactuals.","Mate values separated from cp. Positions already losing are separated from plausible turning points."]}
    for r in sorted(rows,key=lambda r:r["id"]):
        moves=r["moves"];v=[x for x in moves if x["regret_cp"] is not None]
        candidates=[x for x in v if x["regret_cp"]>=100 and x["best_cp"]>=-75]
        mate=[x for x in moves if x["best_mate"] is None and x["played_mate"] is not None and x["played_mate"]<0]
        summary={k:r[k] for k in ("id","arm","mode","opening","color")}
        summary.update({"own_moves":len(moves),"large_cp_regrets":sum(x["regret_cp"]>=100 for x in v),"plausible_turning_points":candidates[:5],"new_losing_mates":mate[:3],"worst_cp":sorted(v,key=lambda x:x["regret_cp"],reverse=True)[:3]})
        report["games"].append(summary)
    pathlib.Path("neural-loss-audit.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--pilot");a.add_argument("--diag");a.add_argument("--root");a.add_argument("--loss",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.pilot:prepare(x.pilot,x.diag)
    elif x.aggregate:aggregate(x.aggregate)
    else:analyze_loss(x.root,x.loss)
