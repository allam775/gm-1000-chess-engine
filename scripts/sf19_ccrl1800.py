"""Frozen guarded 2+1 benchmark. Pair colors, audit clocks and legal PGNs."""
import argparse,collections,hashlib,json,pathlib,random,statistics,time,os,math
import chess,chess.engine,chess.pgn
from scripts import sf19_guarded_preflight as g
from scripts import sf19_guarded_pilot as pilot
from scripts import sf19_personality_audit as p
from scripts import world_championship as world
NAMES={k:world.NAMES[k] for k in ("stockfish","reckless","plenty","obsidian","berserk")}
COUNTS={k:500 if k=="stockfish" else 100 for k in NAMES}
OUT=pathlib.Path("reports/ccrl")
FROZEN=pathlib.Path("build/ccrl-openings.json")
def sha(path):return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()
def freeze():
    p.verify()
    used={p.key(r["fen"]) for r in g.fresh()+p.positions()+pilot.openings()}
    used|={p.key(r["fen"]) for r in json.loads((p.P/"championship-openings.json").read_text())["openings"]}
    groups=collections.defaultdict(list)
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as pg:
        gid=0
        while (game:=chess.pgn.read_game(pg)) is not None:
            gid+=1
            if game.errors:continue
            for i,node in enumerate(game.mainline(),1):
                if not 8<=i<=22:continue
                b=node.board();k=p.key(b.fen());mirror=p.key(b.mirror().fen())
                if k in used or mirror in used or b.is_game_over(claim_draw=True) or b.is_check():continue
                used.update((k,mirror));groups[gid].append(b.fen())
    rng=random.Random(20261205);ids=list(groups);rng.shuffle(ids)
    for a in groups.values():rng.shuffle(a)
    rows=[]
    while len(rows)<500:
        progress=False
        for gid in ids:
            if groups[gid]:
                rows.append({"id":len(rows),"fen":groups[gid].pop(),"source_game":gid});progress=True
                if len(rows)==500:break
        assert progress,("insufficient unique openings",len(rows))
    FROZEN.write_text(json.dumps(rows,indent=2))
    print("Frozen openings",len(rows),"source games",len({r["source_game"] for r in rows}),sha(FROZEN))
def verify():
    p.verify()
    pr=json.loads(pathlib.Path("restored/reports/guarded/preflight.json").read_text())
    assert sha(g.NEW)==pr["new_sha"]
    rows=json.loads(FROZEN.read_text());assert len(rows)==500
    return rows
def play(own,sf,r,white,arm,mode):
    b=chess.Board(r["fen"]);game=chess.pgn.Game();game.setup(b)
    game.headers.update(Event="GM1000 2+1 benchmark",Round=str(r["id"]),White=arm if white else NAMES[arm],Black=NAMES[arm] if white else arm)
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

def shard(kind,i):
    rows=verify();out=OUT/kind/str(i);out.mkdir(parents=True,exist_ok=True);results=[]
    with g.open_e(g.NEW) as own,world.open_engine("world-engine/engine") as opp,(out/"games.pgn").open("w") as pg:
        g.setup(own);own.configure({"Move Overhead":20})
        opts=world.config(opp,kind,{})
        if "Move Overhead" in opp.options:opp.configure({"Move Overhead":20});opts["Move Overhead"]=20
        # Fixed clock, same single core, hash size where supported.
        for r in rows[i*10:i*10+10]:
            for color in ((True,False) if r["id"]%2==0 else (False,True)):
                game,row=play(own,opp,r,color,kind,"clock")
                print(game,file=pg,end="\n\n");pg.flush();results.append(row)
                (out/"results.json").write_text(json.dumps(results))
                print({k:v for k,v in row.items() if k!="timing"},flush=True)
        assert len(results)==20
        (out/"provenance.json").write_text(json.dumps({"kind":kind,"shard":i,"candidate":sha(g.NEW),"opponent":sha("world-engine/engine"),"opening_hash":sha(FROZEN),"pgn":sha(out/"games.pgn"),"opponent_options":opts,"candidate_options":{**g.configs()["GUARD_NO_RECOVERY"],"GM Clock Search":1,"Move Overhead":20,**p.BASE},"affinity":sorted(os.sched_getaffinity(0))}))
def aggregate(root):
    ops=verify();omap={r["id"]:r for r in ops};seen=set();groups=collections.defaultdict(list);prov=collections.defaultdict(list)
    for f in pathlib.Path(root).rglob("provenance.json"):
        pr=json.loads(f.read_text());kind=pr["kind"];prov[kind].append(pr)
        assert pr["candidate"]==sha(g.NEW) and pr["opening_hash"]==sha(FROZEN) and len(pr["affinity"])==1
        assert pr["pgn"]==sha(f.with_name("games.pgn"))
        rows=json.loads(f.with_name("results.json").read_text());assert len(rows)==20
        with f.with_name("games.pgn").open() as pg:
            for r in rows:
                game=chess.pgn.read_game(pg);assert game and not game.errors
                key=(kind,r["opening"],r["color"]);assert key not in seen;seen.add(key)
                assert r["arm"]==kind and r["mode"]=="clock" and r["opening"]//10==pr["shard"] and r["opening"]<COUNTS[kind]
                assert game.board().fen()==chess.Board(omap[r["opening"]]["fen"]).fen()
                assert game.headers["Result"]==r["result"]
                white=r["color"]=="white";assert game.headers["White" if white else "Black"]==kind
                assert game.headers["Black" if white else "White"]==NAMES[kind]
                b=game.end().board();o=b.outcome(claim_draw=True)
                if r["reason"]=="clock-flag":
                    assert not o and r["timing"][-1]["flag"]
                    color=b.turn;expected="1/2-1/2" if b.has_insufficient_material(not color) else "0-1" if color else "1-0"
                else:expected=o.result() if o else "*"
                assert expected==r["result"]
                assert len(r["timing"])==sum(1 for _ in game.mainline_moves())+int(r["reason"]=="clock-flag")
                clocks={chess.WHITE:120.,chess.BLACK:120.};color=game.board().turn
                for t in r["timing"]:
                    assert t["side"]==("own" if color==white else "opponent")
                    assert abs(t["before"]-clocks[color])<1e-7 and t["flag"]==(t["elapsed"]>clocks[color])
                    clocks[color]+=1-t["elapsed"];color=not color
                assert r["classification"]==("win" if expected==("1-0" if white else "0-1") else "loss" if expected==("0-1" if white else "1-0") else "draw" if expected=="1/2-1/2" else "incomplete")
                groups[kind].append(r)
            assert chess.pgn.read_game(pg) is None
    report={"expected":1800,"verified":len(seen),"opponents":{},"limitations":["CCRL-style 2+1, not official CCRL submission or hardware normalization.","500 unique opening FENs, source games reused; other opponents share first 100.","Single CPU affinity; different runner CPU models possible. Wall-time clock with simplified insufficient-material flag rule.","No adjudication except claimable draws; 600-ply cap is incomplete."]}
    for kind in NAMES:
        a=groups[kind];n=2*COUNTS[kind];c=collections.Counter(r["classification"] for r in a)
        assert len({x["opponent"] for x in prov[kind]})==1
        val={"games":len(a),"wins":c["win"],"draws":c["draw"],"losses":c["loss"],"incomplete_or_missing":n-c["win"]-c["draw"]-c["loss"],"score":(c["win"]+.5*c["draw"])/n,"win_rate":c["win"]/n,"flags":sum(r["reason"]=="clock-flag" for r in a)}
        if len(a)==n and not c["incomplete"]:
            blocks=collections.defaultdict(list)
            for r in a:blocks[omap[r["opening"]]["source_game"]].append({"win":1,"draw":.5,"loss":0}[r["classification"]])
            v=[(sum(x),len(x)) for x in blocks.values()];rng=random.Random(20261205);z=[]
            for _ in range(10000):
                s=rng.choices(v,k=len(v));z.append(sum(x for x,y in s)/sum(y for x,y in s))
            z.sort();val["score_ci95"]=[z[250],z[9749]]
        report["opponents"][kind]=val
    pathlib.Path("ccrl-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    assert len(seen)==1800 and all(not x["incomplete_or_missing"] for x in report["opponents"].values())
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--freeze",action="store_true");a.add_argument("--opponent",choices=NAMES);a.add_argument("--shard",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.freeze:freeze()
    elif x.aggregate:aggregate(x.aggregate)
    else:shard(x.opponent,x.shard)
