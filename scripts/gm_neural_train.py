"""Train standalone and residual evaluation networks on CPU, with source-game-disjoint holdout."""
import argparse,collections,hashlib,json,pathlib,random,statistics,time
import numpy as np
import torch
from torch import nn
import chess,chess.engine
from scripts import sf19_personality_audit as p
from scripts.gm_neural_generate import canonical
OUT=pathlib.Path("reports/neural")
CAP=1500.;RESIDUAL_CAP=400.;WIDTH=781
def feat(b):
    if not b.turn:b=b.mirror()
    x=np.zeros(WIDTH,dtype=np.float32)
    for sq,piece in b.piece_map().items():
        x[(0 if piece.color else 6)*64+(piece.piece_type-1)*64+sq]=1
    for j,v in enumerate((b.has_kingside_castling_rights(True),b.has_queenside_castling_rights(True),b.has_kingside_castling_rights(False),b.has_queenside_castling_rights(False))):x[768+j]=float(v)
    if b.ep_square is not None:x[772+chess.square_file(b.ep_square)]=1
    x[780]=min(100,b.halfmove_clock)/100
    return x
def material(b):
    values={1:100,2:320,3:330,4:500,5:900,6:0}
    return sum(values[x.piece_type]*(1 if x.color==b.turn else -1) for x in b.piece_map().values())
def dataset(root):
    shards=[json.loads(f.read_text()) for f in pathlib.Path(root).rglob("data-*.json")]
    assert sorted(r["shard"] for r in shards)==list(range(20))
    assert all(len(r["rows"])==5000 and r["engine_sha256"]==p.HASHES["upstream-pgo"] for r in shards)
    assert len(set.union(*(set(r["source_ids"]) for r in shards)))==sum(len(r["source_ids"]) for r in shards)
    all_seen=set();data={};raw=collections.Counter()
    # Give the held-out splits priority when deduplicating canonical board states.
    for name,indices in (("test",range(18,20)),("validation",range(16,18)),("train",range(16))):
        rows=[]
        for r in sorted(shards,key=lambda x:x["shard"]):
            if r["shard"] not in indices:continue
            for x in r["rows"]:
                raw[name]+=1
                b=chess.Board(x["fen"]);assert b.is_valid() and not b.is_check()
                assert x["source_game"] in r["source_ids"]
                k=canonical(b)
                if k in all_seen:continue
                all_seen.add(k);rows.append(x)
        assert rows
        boards=[chess.Board(r["fen"]) for r in rows]
        x=torch.from_numpy(np.stack([feat(b) for b in boards]))
        y=torch.tensor([np.clip(r["target_cp"],-CAP,CAP) for r in rows],dtype=torch.float32)
        base=torch.tensor([np.clip(r["static_cp"],-CAP,CAP) for r in rows],dtype=torch.float32)
        mat=torch.tensor([np.clip(material(b),-CAP,CAP) for b in boards],dtype=torch.float32)
        data[name]={"rows":rows,"x":x,"y":y,"base":base,"material":mat}
    groups={n:set(r["source_game"] for r in d["rows"]) for n,d in data.items()}
    assert not(groups["train"]&groups["test"] or groups["train"]&groups["validation"] or groups["test"]&groups["validation"])
    return data,dict(raw)
def model(residual):
    return nn.Sequential(nn.Linear(WIDTH+int(residual),128),nn.ReLU(),nn.Linear(128,32),nn.ReLU(),nn.Linear(32,1))
def predict(m,d,residual):
    x=torch.cat((d["x"],d["base"][:,None]/1000),1) if residual else d["x"]
    y=m(x).squeeze(-1)*100
    if residual:y=d["base"]+torch.clamp(y,-RESIDUAL_CAP,RESIDUAL_CAP)
    return torch.clamp(y,-CAP,CAP)
def train(data,residual):
    torch.manual_seed(20261208+int(residual));m=model(residual)
    opt=torch.optim.AdamW(m.parameters(),lr=.001,weight_decay=.0001)
    d=data["train"];best=float("inf");state=None;history=[]
    for epoch in range(16):
        m.train();idx=torch.randperm(len(d["y"]))
        for i in idx.split(512):
            v={k:d[k][i] for k in ("x","base","y")}
            pred=predict(m,v,residual)
            loss=nn.functional.smooth_l1_loss(pred/100,v["y"]/100,beta=1.)
            opt.zero_grad();loss.backward();opt.step()
        m.eval()
        with torch.no_grad():mae=(predict(m,data["validation"],residual)-data["validation"]["y"]).abs().mean().item()
        history.append(mae)
        if mae<best:
            best=mae;state={k:v.detach().clone() for k,v in m.state_dict().items()}
        print("residual",residual,"epoch",epoch+1,"validation_mae",round(mae,3),flush=True)
    assert state is not None;m.load_state_dict(state);m.eval()
    return m,history
def metrics(d,y,stand,res):
    base=d["base"];mat=d["material"]
    ret={}
    for n,v in (("material",mat),("stockfish_static",base),("standalone",stand),("residual",res)):
        err=(v-y).abs()
        ret[n]={"mae_cp":err.mean().item(),"rmse_cp":((v-y).square().mean().sqrt().item()),"large_error_ge_100":int((err>=100).sum()),"n":len(y)}
    blocks=collections.defaultdict(list)
    delta=((res-y).abs()-(base-y).abs()).tolist()
    for r,v in zip(d["rows"],delta):blocks[r["source_game"]].append(v)
    z=[(sum(v),len(v)) for v in blocks.values()];rng=random.Random(20261208);samples=[]
    for _ in range(4000):
        a=rng.choices(z,k=len(z));samples.append(sum(x for x,n in a)/sum(n for x,n in a))
    samples.sort();ret["residual_minus_static_mae_ci95"]=[samples[100],samples[3899]]
    return ret
def run(root):
    torch.set_num_threads(2);torch.manual_seed(20261208);torch.use_deterministic_algorithms(True)
    assert hashlib.sha256((p.P/"upstream-pgo").read_bytes()).hexdigest()==p.HASHES["upstream-pgo"]
    OUT.mkdir(parents=True,exist_ok=True)
    data,raw=dataset(root);stand,hs=train(data,False);res,hr=train(data,True)
    report={"raw_positions":sum(raw.values()),"unique_positions":{k:len(v["rows"]) for k,v in data.items()},"source_games":{k:len({r["source_game"] for r in v["rows"]}) for k,v in data.items()},"validation_history":{"standalone":hs,"residual":hr},"metrics":{},"limitations":["Targets are SF19 20k-node search scores; not ground truth or an independent teacher.","Static evaluation is SF19 UCI eval final score with zero optimism; target and baseline clipped +/-1500cp.","Check and mate scores excluded from regression. Source-game split and canonical board dedup prevent exact board leakage but not all correlated openings.","No C++ integration or playing-strength claim; residual capped +/-400cp. Deep holdout only measures teacher agreement."]}
    with torch.no_grad():
        for k,d in data.items():report["metrics"][k]=metrics(d,d["y"],predict(stand,d,False),predict(res,d,True))
        # Stronger teacher only after training and model selection.
        rng=random.Random(20261209);idx=list(range(len(data["test"]["rows"])));rng.shuffle(idx);idx=idx[:600]
        deep=[];keep=[]
        with chess.engine.SimpleEngine.popen_uci(str((p.P/"upstream-pgo").resolve()),timeout=30) as teacher:
            teacher.configure(p.BASE)
            for j,i in enumerate(idx):
                r=data["test"]["rows"][i];b=chess.Board(r["fen"])
                info=teacher.analyse(b,chess.engine.Limit(nodes=200000),game=object())
                cp=info["score"].pov(b.turn).score()
                if cp is not None:deep.append(np.clip(cp,-CAP,CAP));keep.append(i)
                if j%100==0:print("Deep holdout",j,"/",len(idx),flush=True)
        assert keep
        d={k:(v[keep] if k!="rows" else [v[i] for i in keep]) for k,v in data["test"].items()}
        report["deep_holdout"]={"scheduled":len(idx),"nonmate":len(keep),"metrics":metrics(d,torch.tensor(deep,dtype=torch.float32),predict(stand,d,False),predict(res,d,True))}
        # CPU inference microbench, batch vs single-position; no NPS claim.
        m=res;v=data["test"];one={k:v[k][:1] for k in ("x","base")}
        for _ in range(100):predict(m,one,True)
        start=time.perf_counter()
        for _ in range(2000):predict(m,one,True)
        report["python_residual_single_us"]=(time.perf_counter()-start)/2000*1e6
    torch.save({"standalone":stand.state_dict(),"residual":res.state_dict(),"features":WIDTH,"cp_clip":CAP,"residual_clip":RESIDUAL_CAP},OUT/"gm-neural-100k.pt")
    for name,m in (("standalone",stand),("residual",res)):
        np.savez_compressed(OUT/f"{name}-weights.npz",**{k:v.detach().numpy() for k,v in m.state_dict().items()})
    (OUT/"neural-report.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--input",required=True);run(a.parse_args().input)
