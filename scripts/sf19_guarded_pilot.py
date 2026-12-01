"""Strict clock pilot, balanced opening pairs, no automatic promotion."""
import argparse,collections,hashlib,json,pathlib,random,statistics,time
import chess,chess.engine,chess.pgn
from scripts import sf19_guarded_preflight as g
from scripts import sf19_personality_audit as p
OUT=pathlib.Path("reports/guarded-pilot")
ARMS=("LEGACY","GUARD_NO_LMR","GUARD_NO_RECOVERY")
MODES=("fixed","clock")
def openings():
    used={p.key(r["fen"]) for r in g.fresh()}|{p.key(r["fen"]) for r in p.positions()}
    used|={p.key(r["fen"]) for r in json.loads((p.P/"championship-openings.json").read_text())["openings"]}
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as pg:
        rows=[];i=0
        while (game:=chess.pgn.read_game(pg)) is not None:
            i+=1
            if game.errors:continue
            options=[]
            for n,node in enumerate(game.mainline(),1):
                if not 8<=n<=18:continue
                b=node.board();k=p.key(b.fen())
                if k not in used and not b.is_game_over(claim_draw=True) and not b.is_check():options.append(b.fen())
            if options:
                fen=random.Random(20261204+i).choice(options);used.add(p.key(fen));rows.append({"fen":fen,"source_game":i})
    rng=random.Random(20261204);rng.shuffle(rows);assert len(rows)>=20
    return [dict(x,id=i) for i,x in enumerate(rows[:20])]
def play(own,sf,r,white,arm,mode):
    b=chess.Board(r["fen"]);game=chess.pgn.Game();game.setup(b)
    game.headers.update(Event="Guarded clock pilot",Round=str(r["id"]),White=arm if white else "Stockfish19",Black="Stockfish19" if white else arm)
    opts=g.configs()[arm]
    if mode=="clock" and arm!="LEGACY":opts={**opts,"GM Clock Search":1}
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
def shard(mode,arm,i):
    p.verify();out=OUT/mode/arm/str(i);out.mkdir(parents=True,exist_ok=True);rows=[]
    with g.open_e(g.NEW) as own,g.open_e(p.P/"upstream-pgo") as sf,(out/"games.pgn").open("w") as pg:
        for e in (own,sf):g.setup(e);e.configure({"Move Overhead":20})
        for r in openings()[i*2:i*2+2]:
            for white in ((True,False) if r["id"]%2==0 else (False,True)):
                game,row=play(own,sf,r,white,arm,mode)
                print(game,file=pg,end="\n\n");pg.flush();rows.append(row);(out/"results.json").write_text(json.dumps(rows))
                print({k:v for k,v in row.items() if k!="timing"},flush=True)
        (out/"provenance.json").write_text(json.dumps({"mode":mode,"arm":arm,"shard":i,"candidate_sha256":hashlib.sha256(g.NEW.read_bytes()).hexdigest(),"reference_sha256":p.HASHES["upstream-pgo"],"pgn_sha256":hashlib.sha256((out/"games.pgn").read_bytes()).hexdigest()}))
def aggregate(root):
    rows=[];op={r["id"]:r for r in openings()};hashes=set()
    for f in pathlib.Path(root).rglob("provenance.json"):
        pr=json.loads(f.read_text());hashes.add(pr["candidate_sha256"])
        assert pr["reference_sha256"]==p.HASHES["upstream-pgo"]
        assert hashlib.sha256(f.with_name("games.pgn").read_bytes()).hexdigest()==pr["pgn_sha256"]
        a=json.loads(f.with_name("results.json").read_text());assert len(a)==4
        with f.with_name("games.pgn").open() as pg:
            for r in a:
                game=chess.pgn.read_game(pg);assert game and not game.errors and game.headers["Result"]==r["result"]
                assert r["mode"]==pr["mode"] and r["arm"]==pr["arm"] and r["opening"]//2==pr["shard"]
                assert game.board().fen()==chess.Board(op[r["opening"]]["fen"]).fen()
                b=game.end().board();o=b.outcome(claim_draw=True)
                if r["reason"]=="clock-flag":
                    assert r["mode"]=="clock" and r["timing"][-1]["flag"] and not o
                    color=b.turn
                    expected="1/2-1/2" if b.has_insufficient_material(not color) else "0-1" if color else "1-0"
                else:expected=o.result() if o else "*"
                assert expected==r["result"]
                assert len(r["timing"])==sum(1 for _ in game.mainline_moves())+int(r["reason"]=="clock-flag")
                clocks={chess.WHITE:120.,chess.BLACK:120.};color=game.board().turn;white=r["color"]=="white"
                for t in r["timing"]:
                    assert t["side"]==("own" if color==white else "opponent")
                    if r["mode"]=="clock":
                        assert abs(t["before"]-clocks[color])<1e-7 and t["flag"]==(t["elapsed"]>clocks[color])
                        clocks[color]+=1-t["elapsed"]
                    color=not color
                assert r["classification"]==("win" if expected==("1-0" if white else "0-1") else "loss" if expected==("0-1" if white else "1-0") else "draw" if expected=="1/2-1/2" else "incomplete")
                rows.append(r)
            assert chess.pgn.read_game(pg) is None
    assert len(hashes)==1 and len(rows)==240 and len({(r["mode"],r["arm"],r["opening"],r["color"]) for r in rows})==240
    report={"games":len(rows),"results":{},"limitations":["20 paired openings per arm; pilot only, inadequate to establish small Elo gain.","Source games reused, exact tested FENs excluded.","Clock pilot deducts wall time including UCI overhead, with 1s increment after legal move; simplified insufficient-material flag rule.","Legacy clock arm intentionally uses original inactive patch behavior.","Fixed movetime arm has no hard clock forfeit; incomplete games never counted as wins."]}
    for mode in MODES:
        report["results"][mode]={}
        for arm in ARMS:
            a=[r for r in rows if r["arm"]==arm and r["mode"]==mode];c=collections.Counter(r["classification"] for r in a)
            report["results"][mode][arm]={"wins":c["win"],"draws":c["draw"],"losses":c["loss"],"incomplete":c["incomplete"],"score":(c["win"]+.5*c["draw"])/len(a),"own_flags":sum(r["reason"]=="clock-flag" and r["timing"][-1]["side"]=="own" for r in a),"opponent_flags":sum(r["reason"]=="clock-flag" and r["timing"][-1]["side"]=="opponent" for r in a)}
    pathlib.Path("guarded-pilot-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    assert all(r["classification"]!="incomplete" for r in rows)
if __name__=="__main__":
    p0=argparse.ArgumentParser();p0.add_argument("--mode",choices=MODES);p0.add_argument("--arm",choices=ARMS);p0.add_argument("--shard",type=int);p0.add_argument("--aggregate");a=p0.parse_args()
    if a.aggregate:aggregate(a.aggregate)
    else:shard(a.mode,a.arm,a.shard)
