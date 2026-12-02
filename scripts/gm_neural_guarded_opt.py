"""Compare old and optimized same-weight builds; diagnose reduced-strength guarded variants."""
import argparse,collections,json,pathlib,random,statistics
import chess,chess.engine
from scripts import sf19_guarded_preflight as g
from scripts import sf19_personality_audit as p
from scripts import gm_neural_integration_test as n
from scripts.gm_neural_generate import sha
OUT=pathlib.Path("reports/neural-opt")
NEW=pathlib.Path("build/gm1000-neural-opt")
OLD=pathlib.Path("build/gm1000-neural")
OLD_SHA="b2fd0e1c90c9c3c88ae427b3a434e177e816dfcf139486f561c06c03718501d5"
BASE=g.configs
CONFIGS={"OFF":{"GM Neural Mode":0,"GM Neural Strength":50,"GM Neural Guard":0},
         "OLD_MID50":{"GM Neural Mode":2,"GM Neural Strength":50,"GM Neural Guard":0},
         "END20":{"GM Neural Mode":1,"GM Neural Strength":20,"GM Neural Guard":1},
         "MID10":{"GM Neural Mode":2,"GM Neural Strength":10,"GM Neural Guard":1},
         "MID20":{"GM Neural Mode":2,"GM Neural Strength":20,"GM Neural Guard":1},
         "MID30":{"GM Neural Mode":2,"GM Neural Strength":30,"GM Neural Guard":1}}
def verify():
    p.verify();assert sha(OLD)==OLD_SHA
def preflight():
    verify();OUT.mkdir(parents=True,exist_ok=True);n.NEW=NEW
    parity=n.parity();print("PARITY",parity,flush=True)
    rows=g.fresh();counts={}
    with g.open_e(NEW) as new,g.open_e(OLD) as old:
        for e in (new,old):g.setup(e);e.configure(BASE()["GUARD_NO_RECOVERY"])
        for name in ("OFF","OLD_MID50"):
            new.configure(CONFIGS[name]);old.configure({k:v for k,v in CONFIGS[name].items() if k!="GM Neural Guard"})
            count=0
            for r in rows[::4]:
                b=chess.Board(r["fen"]);lim=chess.engine.Limit(nodes=100000)
                a=p.analyze(new,b,lim);c=p.analyze(old,b,lim)
                assert g.same(a,c),(name,r["id"],a,c);count+=1
            counts[name]=count
    report={"parity":parity,"exact_equivalence":counts,"new_sha":sha(NEW),"old_sha":sha(OLD)}
    (OUT/"preflight.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
def run(shard):
    verify();OUT.mkdir(parents=True,exist_ok=True);rows=g.fresh()[shard*10:shard*10+10];out=[]
    with g.open_e(NEW) as new,g.open_e(OLD) as old,g.open_e(p.P/"upstream-pgo") as teacher:
        for e in (new,old,teacher):g.setup(e)
        for e in (new,old):e.configure(BASE()["GUARD_NO_RECOVERY"])
        old.configure({"GM Neural Mode":2,"GM Neural Strength":50})
        for r in rows:
            b=chess.Board(r["fen"]);res={}
            for mode,lim in (("nodes",chess.engine.Limit(nodes=100000)),("time",chess.engine.Limit(time=.2))):
                names=list(CONFIGS)+["ORIGINAL_MID50"];random.Random(20261222+r["id"]).shuffle(names);res[mode]={}
                for name in names:
                    e=old if name=="ORIGINAL_MID50" else new
                    if e is new:e.configure(CONFIGS[name])
                    res[mode][name]=p.analyze(e,b,lim)
            moves={x["move"] for v in res.values() for x in v.values()}
            teacher_scores={m:p.analyze(teacher,b,chess.engine.Limit(nodes=1000000),[chess.Move.from_uci(m)]) for m in sorted(moves)}
            out.append(dict(r,results=res,teacher=teacher_scores));print("position",r["id"],flush=True)
    (OUT/f"opt-{shard}.json").write_text(json.dumps(out))
def aggregate(root):
    rows=[r for f in pathlib.Path(root).rglob("opt-*.json") for r in json.loads(f.read_text())];assert sorted(r["id"] for r in rows)==list(range(120))
    report={"positions":len(rows),"modes":{},"limitations":["Repeated diagnostic suite, not independent tournament. Fixed-node equivalence gate checks only 30 positions.","Guard changes phase/score/rule50 strength; no claim of isolated contribution for each component.","New cache keyed by board key, exact rule50 and baseline cp; tiny hash collision risk. Capped correction is heuristic."]}
    for mode in ("nodes","time"):
        z={}
        for name in list(CONFIGS)+["ORIGINAL_MID50"]:
            d=[];rat=[];changed=0;mate_worse=0
            for r in rows:
                a=r["results"][mode]["OFF"];b=r["results"][mode][name]
                x=r["teacher"][a["move"]];y=r["teacher"][b["move"]]
                rat.append((b["nodes"]/b["ms"])/(a["nodes"]/a["ms"]));changed+=a["move"]!=b["move"]
                if x["cp"] is not None and y["cp"] is not None:d.append(y["cp"]-x["cp"])
                else:
                    def rank(s):return s["cp"] if s["mate"] is None else (100000-abs(s["mate"]) if s["mate"]>0 else -100000+abs(s["mate"]))
                    mate_worse+=rank(y)<rank(x)
            z[name]={"n":len(d),"mean_delta_cp":statistics.mean(d),"median_delta_cp":statistics.median(d),"winsorized_mean_cp":statistics.mean(max(-100,min(100,x)) for x in d),"large_loss":sum(x<=-100 for x in d),"large_gain":sum(x>=100 for x in d),"mate_worse":mate_worse,"changed":changed,"median_nps_ratio":statistics.median(rat)}
        ratios=[]
        for r in rows:
            a=r["results"][mode]["ORIGINAL_MID50"];b=r["results"][mode]["OLD_MID50"]
            ratios.append((b["nodes"]/b["ms"])/(a["nodes"]/a["ms"]))
        report["modes"][mode]={"configs":z,"optimized_vs_original_mid50_nps_ratio":statistics.median(ratios)}
    pathlib.Path("neural-opt-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--preflight",action="store_true");a.add_argument("--shard",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.preflight:preflight()
    elif x.aggregate:aggregate(x.aggregate)
    else:run(x.shard)
