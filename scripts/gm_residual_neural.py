"""CPU residual neural prototype. Grouped split, no engine integration or promotion."""
import argparse,collections,hashlib,json,pathlib,random,statistics,math
import chess,chess.engine,chess.pgn
import numpy as np
from scripts import sf19_personality_audit as p
from scripts import recover_forensic_artifacts as recovery
DATA=pathlib.Path("build/neural-data")
OUT=pathlib.Path("reports/neural")
def prepare():
    p.verify();DATA.mkdir(parents=True,exist_ok=True)
    recovery.recover(46573720583,r"world-games-(stockfish|reckless|plenty|obsidian|berserk|lc0)-\d+","source-games",150)
    om={r["id"]:r for r in json.loads((p.P/"championship-openings.json").read_text())["openings"]}
    groups=list(sorted({r["source_game"] for r in om.values()}));random.Random(20261206).shuffle(groups)
    split={g:("train" if i<len(groups)*.8 else "validation" if i<len(groups)*.9 else "test") for i,g in enumerate(groups)}
    by=collections.defaultdict(list);seen=set();games=0
    for f in sorted(pathlib.Path("source-games").rglob("provenance.json")):
        pr=json.loads(f.read_text());assert pr["candidate_sha256"]==p.HASHES["gm1000-next"] and pr["opening_sha256"]==p.HASHES["championship-openings.json"]
        assert hashlib.sha256(f.with_name("games.pgn").read_bytes()).hexdigest()==pr["pgn_sha256"]
        rows=json.loads(f.with_name("results.json").read_text());assert len(rows)==40
        with f.with_name("games.pgn").open() as pg:
            for r in rows:
                g=chess.pgn.read_game(pg);assert g and not g.errors and g.headers["Result"]==r["result"]
                b=g.board();assert b.fen()==chess.Board(om[r["opening"]]["fen"]).fen()
                o=g.end().board().outcome(claim_draw=True);assert o and o.result()==r["result"]
                group=om[r["opening"]]["source_game"];s=split[group];games+=1
                for ply,m in enumerate(g.mainline_moves()):
                    b.push(m)
                    if ply%2 or b.is_game_over(claim_draw=True) or b.is_check() or b.legal_moves.count()<2:continue
                    k=min(p.key(b.fen()),p.key(b.mirror().fen()))
                    if k in seen:continue
                    seen.add(k);result=r["result"];target=.5 if result=="1/2-1/2" else float((result=="1-0")==b.turn)
                    by[s].append({"fen":b.fen(),"group":group,"split":s,"outcome":target,"opponent":pr["opponent"]})
            assert chess.pgn.read_game(pg) is None
    assert games==6000
    quotas={"train":80000,"validation":10000,"test":10000};allrows=[]
    for s,n in quotas.items():
        rows=by[s];assert len(rows)>=n,(s,len(rows),n)
        random.Random(20261207).shuffle(rows);allrows+=rows[:n]
    random.Random(20261208).shuffle(allrows)
    for i,r in enumerate(allrows):r["id"]=i
    (DATA/"positions.json").write_text(json.dumps(allrows));print(json.dumps({"verified_games":games,"candidates":{k:len(v) for k,v in by.items()},"selected":quotas,"source_group_counts":dict(collections.Counter(split.values()))},indent=2))
def label(shard):
    p.verify();rows=json.loads((DATA/"positions.json").read_text())[shard*2500:(shard+1)*2500];out=[];OUT.mkdir(parents=True,exist_ok=True)
    with chess.engine.SimpleEngine.popen_uci(str((p.P/"upstream-pgo").resolve()),timeout=30) as e:
        e.configure(p.BASE)
        for r in rows:
            b=chess.Board(r["fen"]);a=p.analyze(e,b,chess.engine.Limit(nodes=20000));d=p.analyze(e,b,chess.engine.Limit(nodes=100000))
            out.append(dict(r,shallow=a["cp"],deep=d["cp"],shallow_mate=a["mate"],deep_mate=d["mate"]))
            if len(out)%250==0:print("labeled",shard,len(out),flush=True)
    (OUT/f"labels-{shard}.json").write_text(json.dumps(out))
def features(row):
    b=chess.Board(row["fen"])
    if not b.turn:b=b.mirror()
    x=np.zeros(778,dtype=np.float32)
    for sq,pc in b.piece_map().items():x[(0 if pc.color else 6)*64+(pc.piece_type-1)*64+sq]=1
    x[768:772]=[b.has_kingside_castling_rights(True),b.has_queenside_castling_rights(True),b.has_kingside_castling_rights(False),b.has_queenside_castling_rights(False)]
    x[772]=min(b.halfmove_clock,100)/100;x[773]=min(b.fullmove_number,100)/100
    x[774]=len(b.piece_map())/32;x[775]=np.clip(row["shallow"],-1000,1000)/1000
    x[776]=b.legal_moves.count()/100;x[777]=float(b.ep_square is not None)
    return x
def train(root):
    from sklearn.neural_network import MLPRegressor
    from sklearn.linear_model import LogisticRegression
    import joblib
    rows=[r for f in pathlib.Path(root).rglob("labels-*.json") for r in json.loads(f.read_text())]
    assert sorted(r["id"] for r in rows)==list(range(100000))
    original={r["id"]:r for r in json.loads((DATA/"positions.json").read_text())}
    assert all(all(r[k]==original[r["id"]][k] for k in ("fen","group","split","outcome","opponent")) for r in rows)
    assert not any(len({r["split"] for r in rows if r["group"]==g})>1 for g in {r["group"] for r in rows})
    finite=[r for r in rows if r["shallow"] is not None and r["deep"] is not None]
    sets={}
    for s in ("train","validation","test"):
        a=[r for r in finite if r["split"]==s];X=np.stack([features(r) for r in a]);base=np.array([np.clip(r["shallow"],-1000,1000) for r in a]);deep=np.array([np.clip(r["deep"],-1000,1000) for r in a]);actual=np.array([r["outcome"] for r in a])
        # Regression target is residual deep search value; auxiliary head is actual game score.
        Y=np.column_stack([np.clip(deep-base,-300,300)/100,2*actual-1])
        sets[s]=(X,base,deep,actual,Y)
    X,b,d,o,Y=sets["train"];model=MLPRegressor(hidden_layer_sizes=(64,32),random_state=20261207,batch_size=512,learning_rate_init=.001,max_iter=1,shuffle=True)
    best=None;history=[];OUT.mkdir(parents=True,exist_ok=True)
    for epoch in range(20):
        model.partial_fit(X,Y)
        V,vbase,vdeep,vo,_=sets["validation"];pred=model.predict(V)
        for scale in (.25,.5,1.):
            for cap in (50,100,200):
                corrected=np.clip(vbase+np.clip(pred[:,0]*100*scale,-cap,cap),-1000,1000)
                mae=float(np.mean(np.abs(corrected-vdeep)))
                item=(mae,epoch,scale,cap)
                if best is None or item<best:
                    best=item;joblib.dump(model,OUT/"residual-model.joblib")
        history.append({"epoch":epoch,"validation_mae_best":best[0]})
        print(history[-1],flush=True)
    model=joblib.load(OUT/"residual-model.joblib");_,epoch,scale,cap=best
    report={"positions":len(rows),"finite":len(finite),"excluded_mate":len(rows)-len(finite),"selection":{"epoch":epoch,"scale":scale,"cap_cp":cap},"splits":{},"history":history,
            "limitations":["Not a standalone NNUE: baseline is shallow 20k-node search, target deeper 100k-node search; runtime integration not done.","Source games come from existing engine tournaments, group split by originating game, canonical duplicate exclusion; no external blind dataset.","Actual game outcome is an auxiliary target and is biased by engine strength and starting position.","Centipawn scores clipped to +/-1000; mate cases excluded from regression.","No Elo claim or engine promotion; only validation selects correction parameters."]}
    for s,(X,b,d,o,Y) in sets.items():
        pred=model.predict(X);c=np.clip(b+np.clip(pred[:,0]*100*scale,-cap,cap),-1000,1000)
        prob=np.clip((pred[:,1]+1)/2,0,1);baseline_prob=1/(1+np.exp(-b/173.7178))
        report["splits"][s]={"n":len(b),"baseline_mae":float(np.mean(abs(b-d))),"corrected_mae":float(np.mean(abs(c-d))),"baseline_rmse":float(np.sqrt(np.mean((b-d)**2))),"corrected_rmse":float(np.sqrt(np.mean((c-d)**2))),"baseline_outcome_mse":float(np.mean((baseline_prob-o)**2)),"neural_outcome_mse":float(np.mean((prob-o)**2)),"large_error_baseline":int(np.sum(abs(b-d)>=100)),"large_error_corrected":int(np.sum(abs(c-d)>=100))}
    np.savez(OUT/"residual-weights.npz",**{f"W{i}":w for i,w in enumerate(model.coefs_)},**{f"b{i}":w for i,w in enumerate(model.intercepts_)})
    (OUT/"neural-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--prepare",action="store_true");a.add_argument("--label",type=int);a.add_argument("--train");x=a.parse_args()
    if x.prepare:prepare()
    elif x.train:train(x.train)
    else:label(x.label)
