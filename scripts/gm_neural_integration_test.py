"""Numerical parity and matched fixed-node/fixed-time diagnostics."""
import argparse,collections,json,pathlib,random,re,statistics,subprocess,time
import chess,chess.engine,numpy as np
from scripts import sf19_guarded_preflight as g
from scripts import sf19_personality_audit as p
from scripts.gm_neural_sparse import features
from scripts.gm_neural_generate import canonical,sha
OUT=pathlib.Path("reports/neural-integration")
NEW=pathlib.Path("build/gm1000-neural")
OLD=pathlib.Path("build/gm1000-guarded")
WEIGHTS=pathlib.Path("trained/residual-sparse-weights.npz")
def calc(b,cp,a):
    idx,aux=features(b)
    acc=a["embedding_int16"][idx].sum(axis=1,dtype=np.int32).astype(np.float32)/256
    h=np.clip(acc+a["bias"],0,1).flatten()
    base=np.float32(np.clip(cp,-1500,1500))
    x=np.concatenate((h,aux,np.array([base/1000],np.float32)))
    raw=(a["head.2.weight"]@np.maximum(0,a["head.0.weight"]@x+a["head.0.bias"])+a["head.2.bias"])[0]*100
    return float(np.clip(base+400*np.tanh(raw/400),-1500,1500)-base)
def parity():
    a=np.load(WEIGHTS,allow_pickle=False);rows=g.fresh();fens=[r["fen"] for r in rows]
    fens+=["r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1","4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1","4k3/P7/8/8/8/8/7p/4K3 w - - 0 1"]
    rng=random.Random(20261221);boards=[]
    for fen in fens:
        b=chess.Board(fen);boards.append(b)
        for _ in range(3):
            if b.is_game_over():break
            b=b.copy();b.push(rng.choice(list(b.legal_moves)))
            if not b.is_check():boards.append(b)
    # Reorder and revisit earlier positions to stress cache rebuild/update correctness.
    boards+=boards[::5];rng.shuffle(boards)
    proc=subprocess.Popen([str(NEW.resolve())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
    def command(s,end):
        proc.stdin.write(s+"\n");proc.stdin.flush();lines=[]
        while True:
            l=proc.stdout.readline();assert l,"engine exited";l=l.strip()
            if l==end:return lines
            lines.append(l)
    errors=[]
    try:
        command("uci","uciok")
        for b in boards:
            if b.is_check():continue
            # Canonical FEN matches the training representation and legal EP.
            raw_ep=b.ep_square
            b=chess.Board(b.fen())
            l=command("position fen "+b.fen()+"\neval\nisready","readyok")
            m=[re.fullmatch(r"GM residual base ([+-]?\d+) delta ([+-]?\d+(?:\.\d+)?)",x) for x in l];m=[x for x in m if x]
            assert len(m)==1,l[-10:];cp=int(m[0][1]);delta=float(m[0][2]);expected=calc(b,cp,a)
            error=abs(delta-expected)
            errors.append(error)
            if error>=.05:
                print("PARITY_MISMATCH",json.dumps({"fen":b.fen(),"raw_ep":raw_ep,"canonical_ep":b.ep_square,"base":cp,"cpp":delta,"python":expected,"error":error}),flush=True)
        assert max(errors)<.05,max(errors)
    finally:
        proc.stdin.write("quit\n");proc.stdin.flush();proc.wait(timeout=10)
    return {"positions":len(errors),"max_abs_cp":max(errors),"mean_abs_cp":statistics.mean(errors)}
def preflight():
    OUT.mkdir(parents=True,exist_ok=True);p.verify()
    z=parity();print("PARITY",z,flush=True)
    base=g.configs()["GUARD_NO_RECOVERY"];rows=g.fresh();checks=[]
    with g.open_e(NEW) as new,g.open_e(OLD) as old:
        for e in (new,old):g.setup(e);e.configure(base)
        new.configure({"GM Neural Mode":0})
        for r in rows[::4]:
            b=chess.Board(r["fen"]);lim=chess.engine.Limit(nodes=100000)
            a=p.analyze(new,b,lim);c=p.analyze(old,b,lim)
            assert g.same(a,c),(r["id"],a,c)
            checks.append(r["id"])
    report={"parity":z,"disabled_exact_positions":len(checks),"new_sha":sha(NEW),"old_sha":sha(OLD)}
    (OUT/"preflight.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
CONFIGS={"OFF":{"GM Neural Mode":0,"GM Neural Strength":50},"END50":{"GM Neural Mode":1,"GM Neural Strength":50},"END100":{"GM Neural Mode":1,"GM Neural Strength":100},"MID50":{"GM Neural Mode":2,"GM Neural Strength":50}}
def diagnostics(shard):
    OUT.mkdir(parents=True,exist_ok=True);p.verify();rows=g.fresh()[shard*10:shard*10+10];res=[]
    with g.open_e(NEW) as e,g.open_e(p.P/"upstream-pgo") as teacher:
        g.setup(e);g.setup(teacher);e.configure(g.configs()["GUARD_NO_RECOVERY"])
        for r in rows:
            b=chess.Board(r["fen"]);out={};names=list(CONFIGS);random.Random(r["id"]+20261221).shuffle(names)
            for mode,lim in (("nodes",chess.engine.Limit(nodes=100000)),("time",chess.engine.Limit(time=.2))):
                out[mode]={}
                for name in names:
                    e.configure(CONFIGS[name]);out[mode][name]=p.analyze(e,b,lim)
            moves={x["move"] for v in out.values() for x in v.values()}
            scores={m:p.analyze(teacher,b,chess.engine.Limit(nodes=1000000),[chess.Move.from_uci(m)]) for m in sorted(moves)}
            res.append(dict(r,results=out,teacher=scores));print("position",r["id"],flush=True)
    (OUT/f"diag-{shard}.json").write_text(json.dumps(res))
def aggregate(root):
    rows=[r for f in pathlib.Path(root).rglob("diag-*.json") for r in json.loads(f.read_text())];assert sorted(r["id"] for r in rows)==list(range(120))
    report={"positions":len(rows),"modes":{},"limitations":["Repeated prior diagnostic FENs, not independent playing strength test.","Static residual is applied to zero-optimism normalized cp, scaled back into internal units. 10/28 pieces are phase proxies, not training phase labels.","Teacher forced 1m-node analysis is approximate; mate results separate."]}
    for mode in ("nodes","time"):
        report["modes"][mode]={}
        for name in CONFIGS:
            a=[];ratios=[];changed=0;mates=0
            for r in rows:
                b=r["results"][mode]["OFF"];x=r["results"][mode][name];s=r["teacher"][b["move"]];t=r["teacher"][x["move"]]
                ratios.append((x["nodes"]/x["ms"])/(b["nodes"]/b["ms"]));changed+=x["move"]!=b["move"]
                if s["cp"] is not None and t["cp"] is not None:a.append(t["cp"]-s["cp"])
                else:
                    def rank(v):return v["cp"] if v["mate"] is None else (100000-abs(v["mate"]) if v["mate"]>0 else -100000+abs(v["mate"]))
                    mates+=rank(t)<rank(s)
            report["modes"][mode][name]={"n":len(a),"mean_delta_cp":statistics.mean(a),"median_delta_cp":statistics.median(a),"large_loss":sum(x<=-100 for x in a),"large_gain":sum(x>=100 for x in a),"mate_worse":mates,"changed":changed,"median_nps_ratio":statistics.median(ratios)}
    pathlib.Path("neural-integration-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--preflight",action="store_true");a.add_argument("--shard",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.preflight:preflight()
    elif x.aggregate:aggregate(x.aggregate)
    else:diagnostics(x.shard)
