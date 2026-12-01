"""Ablation on matched fixed nodes and time, one option at a time and leave-one-out."""
import argparse,collections,json,pathlib,random,statistics
import chess,chess.engine
from scripts import sf19_personality_audit as p
OUT=pathlib.Path("reports/ablation")
KEYS=["GM Retry Cap","GM Adaptive Window","GM Retry Recovery","GM Root LMR Relief"]
def configs():
    on=p.verify();d={"OFF":p.OFF,"ALL":on}
    for k in KEYS:
        short=k.removeprefix("GM ")
        d["ONLY "+short]={**p.OFF,k:on[k]}
        d["WITHOUT "+short]={**on,k:p.OFF[k]}
    return d
def run(shard):
    opts=configs();rows=p.positions()[shard*20:shard*20+20];out=[];OUT.mkdir(parents=True,exist_ok=True)
    with chess.engine.SimpleEngine.popen_uci(str((p.P/"gm1000-next").resolve()),timeout=20) as e,chess.engine.SimpleEngine.popen_uci(str((p.P/"upstream-pgo").resolve()),timeout=20) as teacher:
        e.configure(p.BASE);teacher.configure(p.BASE)
        for r in rows:
            b=chess.Board(r["fen"]);results={}
            for mode,lim in [("nodes",chess.engine.Limit(time=.25,nodes=40000)),("time",chess.engine.Limit(time=.2))]:
                names=list(opts);random.Random(r["id"]+20261202).shuffle(names);results[mode]={}
                for name in names:
                    e.configure(opts[name]);results[mode][name]=p.analyze(e,b,lim)
            moves=sorted({z["move"] for m in results.values() for z in m.values()})
            scores={m:p.analyze(teacher,b,chess.engine.Limit(nodes=1000000),[chess.Move.from_uci(m)]) for m in moves}
            out.append(dict(r,results=results,teacher=scores))
            print("position",r["id"],flush=True)
    (OUT/f"ablation-{shard}.json").write_text(json.dumps(out))
def aggregate(root):
    rows=[r for f in pathlib.Path(root).rglob("ablation-*.json") for r in json.loads(f.read_text())]
    assert sorted(r["id"] for r in rows)==list(range(240));report={}
    for mode in ("nodes","time"):
        valid=[r for r in rows if mode!="nodes" or all(39500<=z["nodes"]<=41000 and z["ms"]<250 for z in r["results"][mode].values())]
        report[mode]={}
        for phase in ("all","opening","middlegame","endgame"):
            rs=[r for r in valid if phase=="all" or r["phase"]==phase]
            common=[r for r in rs if all(r["teacher"][z["move"]]["cp"] is not None for z in r["results"][mode].values())]
            d={}
            for name in configs():
                values=[r["teacher"][r["results"][mode][name]["move"]]["cp"]-r["teacher"][r["results"][mode]["OFF"]["move"]]["cp"] for r in common]
                d[name]={"n":len(values),"mean_delta_vs_off":statistics.mean(values) if values else None,"median_delta":statistics.median(values) if values else None,"loss_ge_100":sum(x<=-100 for x in values),"gain_ge_100":sum(x>=100 for x in values),"changed_move":sum(r["results"][mode][name]["move"]!=r["results"][mode]["OFF"]["move"] for r in rs),"median_depth":statistics.median(r["results"][mode][name]["depth"] for r in rs) if rs else None}
            report[mode][phase]={"valid":len(rs),"common_cp":len(common),"configs":d}
    pathlib.Path("ablation-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--shard",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.aggregate:aggregate(x.aggregate)
    else:run(x.shard)
