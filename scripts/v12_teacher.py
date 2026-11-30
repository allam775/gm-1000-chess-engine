"""Generate independent teacher labels and train a small original MLP.
No trained Stockfish weights are copied. This is research only; the exported
network is not loaded by the tournament engine yet.
"""
import argparse
import hashlib
import json
import pathlib
import random
import time
import chess
import chess.engine
import chess.pgn
import numpy as np

ROOT=pathlib.Path("reports/teacher")
SEED=271230
LIMIT=3200
SHARDS=8

def key(board):
    return " ".join(board.fen(en_passant="legal").split()[:4])

def sample_positions():
    rng=random.Random(SEED)
    groups=[]
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as stream:
        while True:
            game=chess.pgn.read_game(stream)
            if game is None: break
            if game.errors: continue
            positions=[]
            for index,board in enumerate(game.mainline(),1):
                pos=board.board()
                if index>=16 and not pos.is_game_over() and not pos.is_check():
                    positions.append(pos)
            rng.shuffle(positions)
            groups.append(positions[:12])
    assert len(groups)>=300
    ids=list(range(len(groups)))
    rng.shuffle(ids)
    # Hold out entire source games, and remove position duplicates globally.
    test=set(ids[:len(ids)//5])
    seen=set()
    result=[]
    for gid in ids:
        for board in groups[gid]:
            k=key(board)
            mirror=key(board.mirror())
            canonical=min(k,mirror)
            if canonical in seen: continue
            seen.add(canonical)
            result.append(dict(game=gid,split="test" if gid in test else "train",fen=board.fen()))
    rng.shuffle(result)
    return result[:LIMIT]

def label(args):
    ROOT.mkdir(parents=True,exist_ok=True)
    rows=sample_positions()
    part=rows[args.shard::SHARDS]
    output=ROOT/f"labels-{args.shard}.jsonl"
    with chess.engine.SimpleEngine.popen_uci(args.stockfish,timeout=10) as sf, output.open("w") as stream:
        teacher_name=sf.id["name"]
        assert teacher_name.startswith("Stockfish 19"),teacher_name
        sf.configure({"Threads":1,"Hash":32,"Skill Level":20,"UCI_LimitStrength":False})
        for row in part:
            board=chess.Board(row["fen"])
            # Each evaluation starts a new game context; no cross-position hash dependence.
            info=sf.analyse(board,chess.engine.Limit(depth=12),game=object())
            score=info["score"].white().score(mate_score=2000)
            if score is None: continue
            row.update(cp=int(np.clip(score,-1600,1600)),depth=info.get("depth"),
                       nodes=info.get("nodes"))
            stream.write(json.dumps(row)+"\n")
        print(f"Shard {args.shard}: {len(part)} scheduled labels",flush=True)
    (ROOT/f"meta-{args.shard}.json").write_text(json.dumps({
        "teacher":teacher_name,"teacher_sha256":hashlib.sha256(pathlib.Path(args.stockfish).read_bytes()).hexdigest(),
        "skill":20,"depth":12,"shard":args.shard,"scheduled":len(part)}))

def features(board):
    x=np.zeros(773,dtype=np.float32)
    for square,p in board.piece_map().items():
        x[((0 if p.color else 6)+p.piece_type-1)*64+square]=1
    x[768]=1 if board.turn else -1
    x[769]=board.has_kingside_castling_rights(chess.WHITE)
    x[770]=board.has_queenside_castling_rights(chess.WHITE)
    x[771]=board.has_kingside_castling_rights(chess.BLACK)
    x[772]=board.has_queenside_castling_rights(chess.BLACK)
    return x

def material(board):
    values=[0,100,320,335,500,900,0]
    return sum(values[p.piece_type]*(1 if p.color else -1) for p in board.piece_map().values())

def arrays(rows,augment):
    x=[]; y=[]; base=[]
    for r in rows:
        b=chess.Board(r["fen"])
        for pos,sign in [(b,1),(b.mirror(),-1)] if augment else [(b,1)]:
            m=material(pos)
            x.append(features(pos))
            base.append(m)
            y.append(sign*r["cp"])
    return np.stack(x),np.asarray(y,dtype=np.float32),np.asarray(base,dtype=np.float32)

def train(args):
    root=pathlib.Path(args.input)
    rows=[json.loads(line) for f in sorted(root.rglob("labels-*.jsonl")) for line in f.read_text().splitlines()]
    meta=[json.loads(f.read_text()) for f in root.rglob("meta-*.json")]
    assert len(meta)==SHARDS and len({m["teacher_sha256"] for m in meta})==1
    assert len(rows)==sum(m["scheduled"] for m in meta)
    assert len({min(key(chess.Board(r["fen"])),key(chess.Board(r["fen"]).mirror())) for r in rows})==len(rows)
    tr=[r for r in rows if r["split"]=="train"]
    te=[r for r in rows if r["split"]=="test"]
    assert not ({r["game"] for r in tr}&{r["game"] for r in te})
    X,Y,M=arrays(tr,True)
    V,T,B=arrays(te,False)
    rng=np.random.default_rng(SEED)
    W=(rng.normal(0,0.035,(773,64))).astype(np.float32)
    b=np.zeros(64,np.float32)
    u=(rng.normal(0,0.035,64)).astype(np.float32)
    c=np.zeros(1,np.float32)
    target=np.clip((Y-M)/600,-4,4)
    # Adam with a fixed training budget; test is never used to choose epochs.
    params=[W,b,u,c]
    first=[np.zeros_like(p) for p in params]
    second=[np.zeros_like(p) for p in params]
    step=0
    for epoch in range(40):
        for idx in np.array_split(rng.permutation(len(X)),max(1,len(X)//128)):
            xx=X[idx]; yy=target[idx]
            z=xx@W+b
            h=np.maximum(z,0)
            pred=h@u+c[0]
            # Huber residual objective limits outlier influence.
            d=np.clip(pred-yy,-1,1)/len(idx)
            dz=(d[:,None]*u[None,:])*(z>0)
            gradients=[xx.T@dz+0.0001*W,dz.sum(axis=0),h.T@d,np.array([d.sum()],np.float32)]
            step+=1
            for p,g,m,v in zip(params,gradients,first,second):
                m*=0.9; m+=0.1*g
                v*=0.999; v+=0.001*g*g
                p-=0.001*(m/(1-0.9**step))/(np.sqrt(v/(1-0.999**step))+1e-8)
    prediction=np.clip(B+600*(np.maximum(V@W+b,0)@u+c[0]),-1600,1600)
    baseline=np.clip(B,-1600,1600)
    result={"train_positions":len(tr),"test_positions":len(te),"features":773,"hidden":64,
            "teacher":meta[0],"test_mae_material_cp":float(np.abs(T-baseline).mean()),
            "test_mae_network_cp":float(np.abs(T-prediction).mean()),
            "test_rmse_network_cp":float(np.sqrt(np.mean((T-prediction)**2))),
            "epochs":40,"seed":SEED,"limitations":"Small depth-12 teacher set from old games; no engine integration or match-strength claim."}
    ROOT.mkdir(parents=True,exist_ok=True)
    np.savez_compressed(ROOT/"independent-mlp.npz",W=W,b=b,u=u,c=c)
    (ROOT/"training-report.json").write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="action",required=True)
    l=sub.add_parser("label")
    l.add_argument("--shard",type=int,choices=range(SHARDS),required=True)
    l.add_argument("--stockfish",required=True)
    t=sub.add_parser("train")
    t.add_argument("--input",required=True)
    args=p.parse_args()
    if args.action=="label": label(args)
    else: train(args)
if __name__=="__main__":main()
