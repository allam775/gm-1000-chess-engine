"""Frozen upstream Stockfish 19 control; protocol matched to GM1000 world benchmark."""
import argparse,collections,hashlib,json,os,pathlib,random,statistics,time
import chess,chess.engine,chess.pgn
NAMES={"reckless":"Reckless 0.9.0","plenty":"PlentyChess 8.0.0","obsidian":"Obsidian 16.0","berserk":"Berserk 14","lc0":"Lc0 0.32.1 CPU BLAS"}
PREFIX={"stockfish":"stockfish 19","reckless":"reckless","plenty":"plentychess","obsidian":"obsidian","berserk":"berserk","lc0":"lc0"}
CANDIDATE_HASH="50ab7893614c670aa422a6adbc88857bb6eb8f06e36f4d93fac97387912f59b8"
SELECTION_HASH="3549b1c4343b4a1456c07c1ef3541d10cd0f5448465b32cec9116f50ccdc5c8b"
OPENING_HASH="f4fb405691cb971e14a1f4b5f2d81fed738345e4088b43f838cc25ca76a7cd9e"
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def load():
    p=pathlib.Path("build/frozen")
    assert sha(p/"upstream-pgo")==CANDIDATE_HASH
    assert sha(p/"championship-selection.json")==SELECTION_HASH
    assert sha(p/"championship-openings.json")==OPENING_HASH
    sel=json.loads((p/"championship-selection.json").read_text())
    assert sel["name"]=="COMBINED"
    return p,{},json.loads((p/"championship-openings.json").read_text())["openings"]
def config(e,kind,opts):
    if kind=="own":
        assert e.id["name"].startswith("Stockfish 19")
        values={"Threads":1,"Hash":16,"Skill Level":20,"UCI_LimitStrength":False}
    else:
        assert e.id["name"].lower().startswith(PREFIX[kind]),e.id
        values={}
        for key,value in (("Threads",1),("Hash",16),("Skill Level",20),("UCI_LimitStrength",False),("Ponder",False)):
            if key in e.options and key!="Ponder":values[key]=value
        if kind=="lc0":
            values.update({"Backend":"blas","WeightsFile":str(pathlib.Path("world-engine/weights.pb.gz").resolve()),"Threads":1})
            if "MinibatchSize" in e.options:values["MinibatchSize"]=1
        # Explicitly reject opponents with no thread control, rather than silently assuming.
        assert "Threads" in values,(kind,e.options)
    e.configure(values)
    return values
def open_engine(path):
    return chess.engine.SimpleEngine.popen_uci(str(pathlib.Path(path).resolve()),timeout=15)
def smoke(args):
    p,opts,_=load()
    b=chess.Board()
    with open_engine(p/"upstream-pgo") as own,open_engine("world-engine/engine") as opp:
        a=config(own,"own",opts);c=config(opp,args.opponent,opts)
        for e in (own,opp):
            r=e.play(b,chess.engine.Limit(time=0.2))
            assert r.move in b.legal_moves
        print(json.dumps({"own":own.id,"opponent":opp.id,"own_options":a,"opponent_options":c},indent=2))
        pathlib.Path("world-engine/uci.json").write_text(json.dumps({"id":opp.id,"options":c},indent=2))
def play(own,opp,kind,opening,color):
    b=chess.Board(opening["fen"])
    g=chess.pgn.Game();g.setup(b)
    g.headers.update(Event="Stockfish19 matched control CPU",Round=str(opening["id"]),
       White="Stockfish19-Original" if color else NAMES[kind],Black=NAMES[kind] if color else "Stockfish19-Original")
    node=g;marker=object();timing=[];reason="max-ply";result="*"
    try:
        for _ in range(600):
            if b.outcome(claim_draw=True):break
            is_own=b.turn==color;e=own if is_own else opp
            start=time.monotonic()
            r=e.play(b,chess.engine.Limit(time=0.2),game=marker,info=chess.engine.INFO_BASIC)
            assert r.move in b.legal_moves
            timing.append({"side":"own" if is_own else "opponent","ms":round((time.monotonic()-start)*1000,2),
                "depth":r.info.get("depth"),"nodes":r.info.get("nodes")})
            node=node.add_variation(r.move);b.push(r.move)
        o=b.outcome(claim_draw=True)
        if o:reason=o.termination.name;result=o.result()
    except Exception as exc:reason="engine-error: "+repr(exc)
    g.headers["Result"]=result
    win="1-0" if color else "0-1";loss="0-1" if color else "1-0"
    row={"opponent":kind,"opening":opening["id"],"color":"white" if color else "black","result":result,
        "classification":"win" if result==win else "loss" if result==loss else "draw" if result=="1/2-1/2" else "incomplete",
        "reason":reason,"plies":len(timing),"timing":timing}
    return g,row
def shard(args):
    p,opts,openings=load()
    assert len(openings)==500 and {x["id"] for x in openings}==set(range(500))
    out=pathlib.Path("reports/control")/args.opponent/str(args.shard);out.mkdir(parents=True,exist_ok=True)
    rows=[]
    prior=json.loads(next(pathlib.Path("matched-original").rglob("provenance.json")).read_text())
    assert prior["opponent"]==args.opponent and prior["shard"]==args.shard
    assert prior["opening_sha256"]==OPENING_HASH and prior["movetime_seconds"]==0.2
    assert prior["opponent_sha256"]==sha("world-engine/engine")
    assert prior["weights_sha256"]==(sha("world-engine/weights.pb.gz") if args.opponent=="lc0" else None)
    # Persistent engines avoid repeated neural-network initialization. UCI newgame per game.
    with open_engine(p/"upstream-pgo") as own,open_engine("world-engine/engine") as opp,(out/"games.pgn").open("w") as pg:
        a=config(own,"own",opts);c=config(opp,args.opponent,opts)
        # Lc0 weight paths may differ across runners; verify weight bytes above.
        normalize=lambda d:{k:v for k,v in d.items() if k!="WeightsFile"}
        assert normalize(c)==normalize(prior["opponent_options"])
        for e in (own,opp):assert e.play(chess.Board(),chess.engine.Limit(time=0.2)).move in chess.Board().legal_moves
        for opening in openings[args.shard*20:args.shard*20+20]:
            for color in ((chess.WHITE,chess.BLACK) if opening["id"]%2==0 else (chess.BLACK,chess.WHITE)):
                game,row=play(own,opp,args.opponent,opening,color)
                print(game,file=pg,end="\n\n");pg.flush();rows.append(row)
                (out/"results.json").write_text(json.dumps(rows))
                print({k:v for k,v in row.items() if k!="timing"},flush=True)
                if row["classification"]=="incomplete" and row["reason"].startswith("engine-error"):raise RuntimeError(row["reason"])
    (out/"provenance.json").write_text(json.dumps({"opponent":args.opponent,"shard":args.shard,"candidate_sha256":CANDIDATE_HASH,
        "opening_sha256":OPENING_HASH,"opponent_sha256":sha("world-engine/engine"),
        "weights_sha256":sha("world-engine/weights.pb.gz") if args.opponent=="lc0" else None,
        "opponent_options":c,"candidate_options":a,"version":pathlib.Path("world-engine/version.txt").read_text(),
        "pgn_sha256":sha(out/"games.pgn"),"movetime_seconds":0.2,"cpu_affinity":sorted(os.sched_getaffinity(0))},indent=2))
def aggregate(args):
    root=pathlib.Path(args.input)
    p,opts,opens=load();omap={x["id"]:x for x in opens}
    data=collections.defaultdict(list);provs=collections.defaultdict(list);seen=set()
    for path in sorted(root.rglob("provenance.json")):
        pr=json.loads(path.read_text());kind=pr["opponent"];assert kind in NAMES
        assert pr["candidate_sha256"]==CANDIDATE_HASH and pr["opening_sha256"]==OPENING_HASH and pr["movetime_seconds"]==0.2
        assert len(pr["cpu_affinity"])==1
        assert sha(path.with_name("games.pgn"))==pr["pgn_sha256"]
        rows=json.loads(path.with_name("results.json").read_text());assert len(rows)==40
        with path.with_name("games.pgn").open() as stream:
            for row in rows:
                g=chess.pgn.read_game(stream);assert g and not g.errors
                key=(kind,row["opening"],row["color"]);assert key not in seen;seen.add(key)
                assert row["opponent"]==kind and row["opening"]//20==pr["shard"] and row["color"] in ("white","black")
                assert g.board().fen()==chess.Board(omap[row["opening"]]["fen"]).fen()
                white=row["color"]=="white";assert g.headers["White" if white else "Black"]=="Stockfish19-Original"
                assert g.headers["Black" if white else "White"]==NAMES[kind]
                end=g.end().board().outcome(claim_draw=True);res=end.result() if end else "*"
                assert res==row["result"]==g.headers["Result"]
                w="1-0" if white else "0-1";l="0-1" if white else "1-0"
                assert row["classification"]==("win" if res==w else "loss" if res==l else "draw" if res=="1/2-1/2" else "incomplete")
                assert row["plies"]==sum(1 for _ in g.mainline_moves())
            assert chess.pgn.read_game(stream) is None
        data[kind].extend(rows);provs[kind].append(pr)
    report={"expected":5000,"verified_games":len(seen),"opponents":{},"limitations":[
        "Same 500 opening FENs as prior championship, new games, not independent opening sample.",
        "Single CPU logical core affinity and nominal 200ms, no hard forfeits; CPU models can vary.",
        "Lc0 CPU BLAS with small T1 network, not GPU tournament strength; NN cache not equivalent to Hash.",
        "Head-to-head games only, not full round robin; no global Elo inferred.",
        "Incomplete/missing games not counted as wins."]}
    for kind in NAMES:
        rows=data[kind];pvs=provs[kind]
        assert len({(x["opponent_sha256"],x["weights_sha256"]) for x in pvs})<=1
        c=collections.Counter(x["classification"] for x in rows)
        own=[m["ms"] for r in rows for m in r["timing"] if m["side"]=="own"]
        opp=[m["ms"] for r in rows for m in r["timing"] if m["side"]=="opponent"]
        r={"name":NAMES[kind],"scheduled":1000,"verified":len(rows),"wins":c["win"],"draws":c["draw"],"losses":c["loss"],
           "incomplete_or_missing":1000-c["win"]-c["draw"]-c["loss"],"actual_win_rate":c["win"]/1000,
           "score":(c["win"]+0.5*c["draw"])/1000,"own_median_ms":statistics.median(own) if own else None,
           "opp_median_ms":statistics.median(opp) if opp else None,"own_over_250ms":sum(x>250 for x in own),
           "opp_over_250ms":sum(x>250 for x in opp),"provenance":pvs[0] if pvs else None}
        if len(rows)==1000 and not c["incomplete"]:
            blocks=collections.defaultdict(list);points={"win":1,"draw":0.5,"loss":0}
            for x in rows:blocks[omap[x["opening"]]["source_game"]].append(points[x["classification"]])
            v=[(sum(x),len(x)) for x in blocks.values()];rng=random.Random(20261201);z=[]
            for _ in range(10000):
                draw=rng.choices(v,k=len(v));z.append(sum(x[0] for x in draw)/sum(x[1] for x in draw))
            z.sort();r["score_ci95"]=[z[250],z[9749]]
        report["opponents"][kind]=r
    pathlib.Path("control-final.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
    assert len(seen)==5000 and all(not r["incomplete_or_missing"] for r in report["opponents"].values())
if __name__=="__main__":
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="action",required=True)
    for action in ("smoke","play"):
        s=sub.add_parser(action);s.add_argument("--opponent",choices=NAMES,required=True)
        if action=="play":s.add_argument("--shard",type=int,choices=range(25),required=True)
    s=sub.add_parser("aggregate");s.add_argument("--input",required=True)
    a=p.parse_args();{"smoke":smoke,"play":shard,"aggregate":aggregate}[a.action](a)
