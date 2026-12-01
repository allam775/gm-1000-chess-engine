"""Matched hardware build and memory benchmark; no strength promotion."""
import argparse,collections,hashlib,json,pathlib,random,statistics,time,os
import chess,chess.engine
from scripts import sf19_guarded_preflight as g
from scripts import sf19_personality_audit as p
OUT=pathlib.Path("reports/processing")
def sha(f):return hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest()
def measure(e,b,limit,opts):
    e.configure(opts)
    e.configure({"Clear Hash":None})
    t=time.monotonic()
    x=e.analyse(b,limit,game=object())
    elapsed=time.monotonic()-t
    assert x["pv"][0] in b.legal_moves
    return {"move":x["pv"][0].uci(),"score":str(x["score"].pov(b.turn)),"nodes":x["nodes"],"depth":x["depth"],"pv":[m.uci() for m in x["pv"][:8]],"wall_ms":elapsed*1000,"nps":x.get("nps",x["nodes"]/elapsed),"wall_nps":x["nodes"]/elapsed}
def run(shard):
    p.verify()
    OUT.mkdir(parents=True,exist_ok=True)
    positions=g.fresh()
    assert len(positions)==120
    rows=positions[shard*40:shard*40+40]
    paths={n:pathlib.Path("build")/n for n in ("avx2","native")}
    opts={**g.configs()["GUARD_NO_RECOVERY"],**p.BASE}
    out=[]
    with g.open_e(paths["avx2"]) as a,g.open_e(paths["native"]) as b:
        engines={"avx2":a,"native":b}
        for r in rows:
            board=chess.Board(r["fen"])
            order=list(engines);random.Random(r["id"]+20261206).shuffle(order)
            measurements=[]
            for rep in range(3):
                for n in order if rep%2==0 else reversed(order):
                    for mode,lim in [("nodes",chess.engine.Limit(nodes=200000)),("time",chess.engine.Limit(time=.2))]:
                        z=measure(engines[n],board,lim,opts)
                        measurements.append(dict(z,build=n,mode=mode,rep=rep,hash_mb=16))
            # Isolate hash-size effects within a single executable.
            for h in (32,64,128):
                z=measure(b,board,chess.engine.Limit(time=.2),{**opts,"Hash":h})
                measurements.append(dict(z,build="native",mode="hash",rep=0,hash_mb=h))
            out.append(dict(r,measurements=measurements))
            print("position",r["id"],flush=True)
    (OUT/f"processing-{shard}.json").write_text(json.dumps({"shard":shard,"cpu":pathlib.Path("/proc/cpuinfo").read_text().split("\n\n")[0],"affinity":sorted(os.sched_getaffinity(0)),"binaries":{n:sha(f) for n,f in paths.items()},"positions":out}))
def aggregate(root):
    reports=[json.loads(f.read_text()) for f in pathlib.Path(root).rglob("processing-*.json")]
    assert sorted(r["shard"] for r in reports)==[0,1,2]
    assert all(len(r["affinity"])==1 for r in reports)
    rows=[x for r in reports for x in r["positions"]]
    assert sorted(x["id"] for x in rows)==list(range(120))
    summary={"positions":len(rows),"runners":[],"modes":{},"limitations":["Same source, matched PGO AVX2 and native compilation per runner.","Native binary is CPU-specific, not a universal release.","Fixed-node equivalence is a check, not proof of equivalence everywhere.","Hash tests reset hash each position and do not reproduce full games.","No claim of Elo improvement until paired games."]}
    for r in reports:
        summary["runners"].append({"shard":r["shard"],"cpu":next((x.split(":",1)[1].strip() for x in r["cpu"].splitlines() if x.startswith("model name")),"unknown"),"binaries":r["binaries"]})
    for mode in ("nodes","time"):
        ratios=[];mismatches=0;depth=[]
        for r in rows:
            for rep in range(3):
                a,b=[next(x for x in r["measurements"] if x["mode"]==mode and x["build"]==n and x["rep"]==rep) for n in ("avx2","native")]
                ratios.append(b["wall_nps"]/a["wall_nps"]);depth.append(b["depth"]-a["depth"])
                mismatches+=any(a[k]!=b[k] for k in ("move","score","depth","nodes","pv"))
        summary["modes"][mode]={"pairs":len(ratios),"median_speed_ratio":statistics.median(ratios),"mean_depth_delta":statistics.mean(depth),"decision_or_trace_mismatches":mismatches}
    summary["hash"]={}
    for h in (16,32,64,128):
        a=[next(x for x in r["measurements"] if x["build"]=="native" and x["hash_mb"]==h and x["mode"]==("time" if h==16 else "hash") and x["rep"]==0) for r in rows]
        summary["hash"][str(h)]={"median_nps":statistics.median(x["wall_nps"] for x in a),"median_depth":statistics.median(x["depth"] for x in a)}
    pathlib.Path("processing-final.json").write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--shard",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.aggregate:aggregate(x.aggregate)
    else:run(x.shard)
