"""Frozen 1800-game 2+1 head-to-head benchmark; not an official CCRL rating."""
import argparse,collections,hashlib,json,pathlib,random,statistics,time,math,os
import chess,chess.engine,chess.pgn
from scripts import sf19_guarded_preflight as g
from scripts import sf19_personality_audit as p
from scripts import sf19_guarded_pilot as pilot
from scripts import world_championship as w
OUT=pathlib.Path("reports/ccrl")
F=pathlib.Path("build/ccrl")
NAMES={k:w.NAMES[k] for k in ("stockfish","reckless","plenty","obsidian","berserk")}
COUNTS={k:500 if k=="stockfish" else 100 for k in NAMES}
def sha(x):return hashlib.sha256(pathlib.Path(x).read_bytes()).hexdigest()
def freeze():
    p.verify();F.mkdir(parents=True,exist_ok=True)
    used={p.key(r["fen"]) for r in g.fresh()+p.positions()+pilot.openings()}
    used|={p.key(r["fen"]) for r in json.loads((p.P/"championship-openings.json").read_text())["openings"]}
    candidates=collections.defaultdict(list)
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as pg:
        gid=0
        while (game:=chess.pgn.read_game(pg)) is not None:
            gid+=1
            if game.errors:continue
            for n,node in enumerate(game.mainline(),1):
                if not 8<=n<=20:continue
                b=node.board();k=p.key(b.fen());mirror=p.key(b.mirror().fen())
                if k in used or mirror in used or b.is_game_over(claim_draw=True) or b.is_check():continue
                used.update((k,mirror));candidates[gid].append(b.fen())
    rng=random.Random(20261205)
    ids=list(candidates);rng.shuffle(ids)
    for a in candidates.values():rng.shuffle(a)
    rows=[]
    while len(rows)<500:
        old=len(rows)
        for gid in ids:
            if candidates[gid]:rows.append({"id":len(rows),"source_game":gid,"fen":candidates[gid].pop()})
            if len(rows)==500:break
        assert len(rows)>old
    (F/"openings.json").write_text(json.dumps(rows))
    cfg={**g.configs()["GUARD_NO_RECOVERY"],"GM Clock Search":1,"Move Overhead":20}
    pr=json.loads(pathlib.Path("restored/reports/guarded/preflight.json").read_text())
    assert sha(g.NEW)==pr["new_sha"]
    (F/"manifest.json").write_text(json.dumps({"candidate_sha256":sha(g.NEW),"reference_sha256":p.HASHES["upstream-pgo"],"openings_sha256":sha(F/"openings.json"),"options":cfg,"counts":COUNTS,"clock":[120,1]},indent=2))
    print((F/"manifest.json").read_text())
def play(own,sf,r,white,arm,mode):
    b=chess.Board(r["fen"]);game=chess.pgn.Game();game.setup(b)
    game.headers.update(Event="Guarded clock pilot",Round=str(r["id"]),White="GM1000-GUARDED" if white else arm,Black=arm if white else "GM1000-GUARDED")
    opts=g.configs()["GUARD_NO_RECOVERY"]
    if mode=="clock":opts={**opts,"GM Clock Search":1}
    # LEGACY clock arm is an inactive-patch control, not the original 200ms behavior.
    own.configure(opts);node=game;marker=object();clocks={chess.WHITE:120.,chess.BLACK:120.}
    result="*";reason="max-ply";timing=[]
    for _ in range(600):
        if (o:=b.outcome(claim_draw=True)) is not None:result=o.result();reason=o.termination.name;break
        color=b.turn;e=own if color==white else sf
        limit=chess.engine.Limit(time=.2) if mode=="fixed" else chess.engine.Limit(white_clock=clocks[chess.WHITE],black_clock=clocks[chess.BLACK],white_inc=1,black_inc=1)
        start=time.monotonic()
        try:reply=e.play(b,limit,game=marker,info=chess.engine.INFO_BASIC)
        except Exception as exc:reason="engine-error: "+repr(exc);break
        elapsed=time.monotonic()-start
        assert reply.move in b.legal_moves
        before=clocks[color] if mode=="clock" else None
        flag=mode=="clock" and elapsed>before
        timing.append({"side":"own" if color==white else "opponent","elapsed":elapsed,"before":before,"flag":flag,"depth":reply.info.get("depth"),"nodes":reply.info.get("nodes")})
        if flag:
            result="1/2-1/2" if b.has_insufficient_material(not color) else "0-1" if color else "1-0"
            reason="clock-flag";break
        if mode=="clock":clocks[color]=before-elapsed+1
        node=node.add_variation(reply.move);b.push(reply.move)
    if reason=="max-ply" and (o:=b.outcome(claim_draw=True)) is not None:result=o.result();reason=o.termination.name
    game.headers["Result"]=result
    win="1-0" if white else "0-1";loss="0-1" if white else "1-0"
    return game,{"arm":arm,"mode":mode,"opening":r["id"],"color":"white" if white else "black","result":result,"reason":reason,"classification":"win" if result==win else "loss" if result==loss else "draw" if result=="1/2-1/2" else "incomplete","timing":timing}

def run(kind,i):
    manifest=json.loads((F/"manifest.json").read_text())
    assert sha(g.NEW)==manifest["candidate_sha256"] and sha(F/"openings.json")==manifest["openings_sha256"]
    assert manifest["options"]=={**g.configs()["GUARD_NO_RECOVERY"],"GM Clock Search":1,"Move Overhead":20}
    rows=json.loads((F/"openings.json").read_text());assert len(rows)==500
    out=OUT/kind/str(i);out.mkdir(parents=True,exist_ok=True);records=[]
    opp=p.P/"upstream-pgo" if kind=="stockfish" else pathlib.Path("world-engine/engine")
    if kind=="stockfish":assert sha(opp)==p.HASHES["upstream-pgo"]
    with g.open_e(g.NEW) as own,g.open_e(opp) as sf,(out/"games.pgn").open("w") as pg:
        g.setup(own);own.configure({"Move Overhead":20})
        options=w.config(sf,kind,{})
        if "Move Overhead" in sf.options:sf.configure({"Move Overhead":20});options["Move Overhead"]=20
        for r in rows[i*5:min(i*5+5,COUNTS[kind])]:
            for color in ((True,False) if r["id"]%2==0 else (False,True)):
                game,row=play(own,sf,r,color,NAMES[kind],"clock")
                row["opponent"]=kind
                print(game,file=pg,end="\n\n");pg.flush();records.append(row)
                (out/"results.json").write_text(json.dumps(records))
                print({k:v for k,v in row.items() if k!="timing"},flush=True)
        (out/"provenance.json").write_text(json.dumps({"opponent":kind,"shard":i,"candidate":sha(g.NEW),"opponent_hash":sha(opp),"manifest":sha(F/"manifest.json"),"pgn":sha(out/"games.pgn"),"opponent_options":options,"cpu":sorted(os.sched_getaffinity(0))}))
def aggregate(root):
    m=json.loads((F/"manifest.json").read_text());op={r["id"]:r for r in json.loads((F/"openings.json").read_text())};data=collections.defaultdict(list);seen=set();hashes=collections.defaultdict(set);report={"games":0,"opponents":{},"limitations":["CCRL-style 2+1, not official CCRL or hardware-normalized rating.","One logical core, 16MB Hash when supported; same CPU within game, runners may differ.","New exact opening FENs from reused source games, paired colors.","No engine adjudication, max 600 plies counted incomplete; clock flag insufficient material simplified."]}
    for f in pathlib.Path(root).rglob("provenance.json"):
        pr=json.loads(f.read_text());kind=pr["opponent"]
        assert pr["manifest"]==sha(F/"manifest.json") and pr["candidate"]==m["candidate_sha256"] and len(pr["cpu"])==1
        assert sha(f.with_name("games.pgn"))==pr["pgn"];hashes[kind].add(pr["opponent_hash"])
        a=json.loads(f.with_name("results.json").read_text());assert len(a)==10
        with f.with_name("games.pgn").open() as pg:
            for r in a:
                game=chess.pgn.read_game(pg);assert game and not game.errors and game.headers["Result"]==r["result"]
                key=(kind,r["opening"],r["color"]);assert key not in seen;seen.add(key)
                assert r["opponent"]==kind and r["opening"]//5==pr["shard"] and r["opening"]<COUNTS[kind]
                white=r["color"]=="white"
                assert game.headers["White" if white else "Black"]=="GM1000-GUARDED" and game.headers["Black" if white else "White"]==NAMES[kind]
                assert game.board().fen()==chess.Board(op[r["opening"]]["fen"]).fen()
                b=game.end().board();o=b.outcome(claim_draw=True)
                if r["reason"]=="clock-flag":
                    assert r["timing"][-1]["flag"] and not o
                    expected="1/2-1/2" if b.has_insufficient_material(not b.turn) else "0-1" if b.turn else "1-0"
                else:expected=o.result() if o else "*"
                assert expected==r["result"]
                assert len(r["timing"])==sum(1 for _ in game.mainline_moves())+int(r["reason"]=="clock-flag")
                clocks={True:120.,False:120.};color=game.board().turn
                for t in r["timing"]:
                    assert t["side"]==("own" if color==white else "opponent") and abs(t["before"]-clocks[color])<1e-7 and t["flag"]==(t["elapsed"]>clocks[color])
                    clocks[color]+=1-t["elapsed"];color=not color
                assert r["classification"]==("win" if expected==("1-0" if white else "0-1") else "loss" if expected==("0-1" if white else "1-0") else "draw" if expected=="1/2-1/2" else "incomplete")
                data[kind].append(r)
            assert chess.pgn.read_game(pg) is None
    report["games"]=len(seen)
    for kind,count in COUNTS.items():
        a=data[kind];c=collections.Counter(r["classification"] for r in a);assert len(hashes[kind])<=1
        q=(c["win"]+.5*c["draw"])/(2*count);z={"scheduled":2*count,"played":len(a),"wins":c["win"],"draws":c["draw"],"losses":c["loss"],"incomplete_or_missing":2*count-c["win"]-c["draw"]-c["loss"],"score":q,"actual_win_rate":c["win"]/(2*count),"own_flags":sum(r["reason"]=="clock-flag" and r["timing"][-1]["side"]=="own" for r in a),"opponent_flags":sum(r["reason"]=="clock-flag" and r["timing"][-1]["side"]=="opponent" for r in a)}
        if not z["incomplete_or_missing"]:
            blocks=collections.defaultdict(list)
            for r in a:blocks[op[r["opening"]]["source_game"]].append({"win":1,"draw":.5,"loss":0}[r["classification"]])
            v=[(sum(x),len(x)) for x in blocks.values()];rng=random.Random(20261205);samples=[]
            for _ in range(10000):
                d=rng.choices(v,k=len(v));samples.append(sum(x for x,n in d)/sum(n for x,n in d))
            samples.sort();z["score_ci95"]=[samples[250],samples[9749]];z["relative_elo"]=400*math.log10(q/(1-q)) if 0<q<1 else None
        report["opponents"][kind]=z
    pathlib.Path("ccrl-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    assert len(seen)==1800 and all(not x["incomplete_or_missing"] for x in report["opponents"].values())
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--freeze",action="store_true");a.add_argument("--kind",choices=NAMES);a.add_argument("--shard",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.freeze:freeze()
    elif x.aggregate:aggregate(x.aggregate)
    else:run(x.kind,x.shard)
