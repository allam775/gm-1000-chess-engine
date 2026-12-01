"""Compact sparse NNUE-style training, untouched holdout and quantized export."""
import argparse,collections,gzip,hashlib,json,pathlib,random
import numpy as np
import torch
from torch import nn
import chess,chess.engine
from scripts import sf19_personality_audit as p
from scripts.gm_neural_generate import canonical,sha
from scripts.gm_neural_million_generate import groups,split,TARGET,LABEL_NODES
from scripts.gm_neural_sparse import FEATURES,MAX_PIECES,HIDDEN,AUX,features,material,ids,update
OUT=pathlib.Path("reports/million-neural")
CAP=1500.;Q=256
def dataset(root,smoke):
    metas={int(x.stem.split("-")[-1]):x for x in pathlib.Path(root).rglob("meta-*.json")}
    required={0,80,90} if smoke else set(range(100));assert set(metas)==required
    pool=groups();seen=set();data={};metadata=[]
    for name in ("test","validation","train"):
        si=sorted(i for i in required if split(i)==name);cap=sum(json.loads(metas[i].read_text())["count"] for i in si)
        arr=np.zeros((cap,2,MAX_PIECES),np.int32);aux=np.zeros((cap,AUX),np.float32);nums=np.zeros((cap,3),np.float32);source=np.zeros(cap,np.int16);ph=np.zeros(cap,np.uint8)
        fens=[];n=0;raw=0
        for i in si:
            m=json.loads(metas[i].read_text());f=metas[i].with_name(f"data-{i:03d}.jsonl.gz")
            assert m["shard"]==i and m["split"]==name and m["smoke"]==smoke and m["teacher_sha256"]==p.HASHES["upstream-pgo"]
            assert m["source_ids"]==[x[0] for x in pool[i]] and m["count"]==m["target"]
            assert smoke or (m["count"]==TARGET and m["label_budget"]==LABEL_NODES)
            assert sha(f)==m["data_sha256"];metadata.append(m);nr=0
            with gzip.open(f,"rt") as stream:
                for line in stream:
                    r=json.loads(line);nr+=1;raw+=1;assert r["source_game"] in m["source_ids"]
                    b=chess.Board(r["fen"]);assert b.is_valid() and not b.is_check()
                    key=hashlib.blake2b(canonical(b).encode(),digest_size=16).digest()
                    if key in seen:continue
                    seen.add(key);arr[n],aux[n]=features(b)
                    nums[n]=np.clip([r["target_cp"],r["static_cp"],material(b)],-CAP,CAP)
                    source[n]=r["source_game"];ph[n]={"opening":0,"middlegame":1,"endgame":2}[r["phase"]]
                    if name=="test":fens.append(r["fen"])
                    n+=1
            assert nr==m["count"];print("loaded",name,i,"unique",n,"raw",raw,flush=True)
        assert n>0
        data[name]={"ids":torch.from_numpy(arr[:n]),"aux":torch.from_numpy(aux[:n]),"nums":torch.from_numpy(nums[:n]),"source":source[:n],"phase":ph[:n],"fens":fens,"raw":raw}
    s=[set(d["source"]) for d in data.values()];assert sum(map(len,s))==len(set.union(*s))
    return data,metadata
class Net(nn.Module):
    def __init__(self,residual):
        super().__init__();self.residual=residual
        self.embedding=nn.EmbeddingBag(FEATURES,HIDDEN,mode="sum",padding_idx=0,sparse=True);nn.init.normal_(self.embedding.weight,std=.018)
        with torch.no_grad():self.embedding.weight[0].zero_()
        self.bias=nn.Parameter(torch.zeros(HIDDEN));self.head=nn.Sequential(nn.Linear(2*HIDDEN+AUX+1,32),nn.ReLU(),nn.Linear(32,1))
    def forward(self,idx,aux,nums,quantized=False):
        base=nums[:,1 if self.residual else 2];idx=idx.reshape(-1,MAX_PIECES).long()
        if quantized:
            w=torch.round(self.embedding.weight.detach()*Q).clamp(-32767,32767)/Q
            acc=nn.functional.embedding_bag(idx,w,mode="sum",padding_idx=0)
        else:acc=self.embedding(idx)
        h=torch.clamp(acc+self.bias,0,1).reshape(-1,2*HIDDEN)
        raw=self.head(torch.cat((h,aux,base[:,None]/1000),dim=1)).squeeze(1)*100
        limit=400 if self.residual else 2000
        return torch.clamp(base+limit*torch.tanh(raw/limit),-CAP,CAP)
def subset(d,i):return d["ids"][i],d["aux"][i],d["nums"][i]
@torch.no_grad()
def pred(m,d,q=False):
    m.eval();return torch.cat([m(*subset(d,i),quantized=q) for i in torch.arange(len(d["nums"])).split(2048)])
def fit(d,residual,epochs):
    torch.manual_seed(20261218+int(residual));m=Net(residual);o1=torch.optim.SparseAdam(m.embedding.parameters(),lr=.003);o2=torch.optim.AdamW([m.bias,*m.head.parameters()],lr=.001,weight_decay=.0001)
    best=float("inf");state=None;history=[];stale=0
    for ep in range(epochs):
        m.train();tr=d["train"]
        for i in torch.randperm(len(tr["nums"])).split(1024):
            x=subset(tr,i);o1.zero_grad();o2.zero_grad();loss=nn.functional.smooth_l1_loss(m(*x)/100,x[2][:,0]/100,beta=.75);loss.backward();o1.step();o2.step()
        v=d["validation"];mae=(pred(m,v)-v["nums"][:,0]).abs().mean().item();history.append(mae)
        print("residual",residual,"epoch",ep+1,"validation_mae",mae,flush=True)
        if mae<best:best=mae;state={k:v.detach().clone() for k,v in m.state_dict().items()};stale=0
        else:stale+=1
        if stale>=4:break
    assert state is not None;m.load_state_dict(state);return m.eval(),history
def metrics(y,models,source,phase):
    def stats(x):
        e=(x-y).abs();return {"mae_cp":e.mean().item(),"rmse_cp":((x-y).square().mean().sqrt().item()),"large_error_ge_100":int((e>=100).sum()),"n":len(y)}
    r={k:stats(v) for k,v in models.items()}
    delta=((models["residual"]-y).abs()-(models["stockfish_static"]-y).abs()).numpy();z=[]
    for g in np.unique(source):
        a=delta[source==g];z.append((float(a.sum()),len(a)))
    rng=random.Random(20261218);samples=[]
    for _ in range(4000):
        v=rng.choices(z,k=len(z));samples.append(sum(x for x,n in v)/sum(n for x,n in v))
    samples.sort();r["residual_minus_static_mae_ci95"]=[samples[100],samples[3899]]
    r["by_phase"]={}
    for i,k in enumerate(("opening","middlegame","endgame")):
        mask=torch.from_numpy(phase==i)
        if mask.any():r["by_phase"][k]={n:float((v[mask]-y[mask]).abs().mean()) for n,v in models.items()}
    return r
def predictions(a,b,d):return {"material":d["nums"][:,2],"stockfish_static":d["nums"][:,1],"standalone":pred(a,d),"residual":pred(b,d)}
def accumulator_test(m,fens,smoke):
    w=torch.round(m.embedding.weight.detach()*Q).clamp(-32767,32767).to(torch.int16).numpy();rng=random.Random(20261219);fens=list(fens);rng.shuffle(fens)
    n=0;rebuild=0;special=collections.Counter()
    for fen in fens[:32 if smoke else 256]+["r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1","4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1","4k3/P7/8/8/8/8/7p/4K3 w - - 0 1"]:
        b=chess.Board(fen)
        for mv in list(b.legal_moves):
            c=b.copy(stack=False);c.push(mv)
            for color in (True,False):
                a=w[ids(b,color)].sum(axis=0,dtype=np.int32);z,reb=update(b,c,color,a,w)
                assert np.array_equal(z,w[ids(c,color)].sum(axis=0,dtype=np.int32))
                n+=1;rebuild+=reb;special["castling"]+=b.is_castling(mv);special["en_passant"]+=b.is_en_passant(mv);special["promotion"]+=bool(mv.promotion)
    assert all(special[k]>0 for k in ("castling","en_passant","promotion"))
    return w,{"exact_accumulator_updates":n,"king_frame_rebuilds":rebuild,"special_move_checks":dict(special)}
def run(root,smoke):
    torch.set_num_threads(2);torch.use_deterministic_algorithms(True);assert sha(p.P/"upstream-pgo")==p.HASHES["upstream-pgo"]
    OUT.mkdir(parents=True,exist_ok=True);d,meta=dataset(root,smoke);a,ha=fit(d,False,1 if smoke else 20);b,hb=fit(d,True,1 if smoke else 20)
    report={"smoke":smoke,"raw_positions":sum(x["raw"] for x in d.values()),"unique_positions":{k:len(v["nums"]) for k,v in d.items()},"source_games":{k:len(set(v["source"])) for k,v in d.items()},"actual_teacher_nodes":sum(m["actual_label_nodes"] for m in meta),"validation_history":{"standalone":ha,"residual":hb},"architecture":{"features":FEATURES,"accumulator_width":HIDDEN,"king_buckets":8,"perspectives":2,"quantization_scale":Q},"metrics":{},"limitations":["Original weights, same Stockfish teacher; standalone starts from material, residual from static SF.","200k labels not ground truth; check and mate excluded; clipped +/-1500cp.","Source splits disjoint, old source corpus reused; correlated openings possible.","Incremental arithmetic reference implementation, int16 embedding and float head; no optimized C++ integration or strength claim."]}
    with torch.no_grad():
        for name,x in d.items():
            if name!="train":report["metrics"][name]=metrics(x["nums"][:,0],predictions(a,b,x),x["source"],x["phase"])
        test=d["test"];rng=random.Random(20261219);idx=list(range(len(test["nums"])));rng.shuffle(idx);idx=idx[:min(len(idx),24 if smoke else 2000)]
        deep=[];keep=[]
        with chess.engine.SimpleEngine.popen_uci(str((p.P/"upstream-pgo").resolve()),timeout=60) as teacher:
            teacher.configure(p.BASE)
            for j,i in enumerate(idx):
                teacher.configure({"Clear Hash":None});pos=chess.Board(test["fens"][i]);info=teacher.analyse(pos,chess.engine.Limit(nodes=10000 if smoke else 1000000),game=object());cp=info["score"].pov(pos.turn).score()
                if cp is not None:deep.append(np.clip(cp,-CAP,CAP));keep.append(i)
                if j%100==0:print("deep holdout",j,"/",len(idx),flush=True)
        assert keep
        x={k:test[k][keep] for k in ("ids","aux","nums","source","phase")}
        report["deep_holdout"]={"scheduled":len(idx),"nonmate":len(keep),"nodes_per_position":10000 if smoke else 1000000,"metrics":metrics(torch.tensor(deep,dtype=torch.float32),predictions(a,b,x),x["source"],x["phase"])}
        for name,m in (("standalone",a),("residual",b)):
            w,inc=accumulator_test(m,test["fens"],smoke);err=(pred(m,test)-pred(m,test,True)).abs()
            report[name+"_quantization"]={"mean_abs_cp":err.mean().item(),"max_abs_cp":err.max().item(),**inc}
            np.savez_compressed(OUT/f"{name}-sparse-weights.npz",embedding_int16=w,scale=np.array(Q),**{k:v.detach().numpy() for k,v in m.state_dict().items() if k!="embedding.weight"})
    torch.save({"standalone":a.state_dict(),"residual":b.state_dict(),"feature_schema":"king-bucket-v1","cap":CAP},OUT/"gm-neural-million.pt")
    (OUT/"million-report.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--input",required=True);a.add_argument("--smoke",action="store_true");x=a.parse_args();run(x.input,x.smoke)
