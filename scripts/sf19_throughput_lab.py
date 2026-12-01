"""Paired same-runner CPU throughput test; build variants are not Elo claims."""
import argparse,collections,json,pathlib,random,statistics,time,hashlib,os
import chess,chess.engine
from scripts import sf19_guarded_preflight as g
from scripts import sf19_personality_audit as p
def main():
    p.verify();paths={x.name:x for x in pathlib.Path("build/variants").iterdir() if x.is_file() and os.access(x,os.X_OK)}
    assert "avx2" in paths and "stockfish" in paths and len(paths)>=3,paths
    suite=g.fresh()[::10];rows=[]
    config={**g.configs()["GUARD_NO_RECOVERY"],"GM Clock Search":1}
    for i,r in enumerate(suite):
        b=chess.Board(r["fen"])
        names=list(paths);random.Random(20261206+i).shuffle(names)
        for rep in range(3):
            for n in names if rep%2==0 else reversed(names):
                with g.open_e(paths[n]) as e:
                    g.setup(e)
                    if n!="stockfish":e.configure(config)
                    e.analyse(b,chess.engine.Limit(nodes=100000),game=object())
                    x=p.analyze(e,b,chess.engine.Limit(nodes=1000000))
                    assert x["nodes"]>900000
                    rows.append(dict(id=i,rep=rep,name=n,**x))
        print("position",i,flush=True)
    ref={(x["id"],x["rep"]):x for x in rows if x["name"]=="avx2"}
    report={"cpu":pathlib.Path("/proc/cpuinfo").read_text().split("model name")[1].split("\n")[0],"affinity":sorted(os.sched_getaffinity(0)),"variants":{},"limitations":["Same machine within run; results apply to that CPU.","Fixed-node experiments do not exercise short-time-only modifications.","PGO builds may differ by architecture; no strength claim.","Median wall throughput includes UCI overhead."]}
    for name,path in paths.items():
        a=[x for x in rows if x["name"]==name]
        ratios=[(x["nodes"]/x["ms"])/(ref[x["id"],x["rep"]]["nodes"]/ref[x["id"],x["rep"]]["ms"]) for x in a]
        report["variants"][name]={"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"median_nps":statistics.median(x["nodes"]*1000/x["ms"] for x in a),"median_ratio_vs_avx2":statistics.median(ratios),"matching_moves":sum(x["move"]==ref[x["id"],x["rep"]]["move"] for x in a),"matching_search":sum(all(x[k]==ref[x["id"],x["rep"]][k] for k in ("move","cp","mate","nodes","depth")) for x in a),"tests":len(a)}
    pathlib.Path("throughput-final.json").write_text(json.dumps(report,indent=2));pathlib.Path("throughput-raw.json").write_text(json.dumps(rows));print(json.dumps(report,indent=2))
if __name__=="__main__":main()
