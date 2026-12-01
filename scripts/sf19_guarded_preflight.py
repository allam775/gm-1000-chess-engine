"""Preflight: frozen provenance, equivalence, fresh positions, clocks and decision tails."""
import argparse,collections,hashlib,json,pathlib,random,statistics,time
import chess,chess.engine,chess.pgn
from scripts import sf19_personality_audit as p
from scripts.sf19_retry_next_preflight import suite
OUT=pathlib.Path("reports/guarded")
NEW=pathlib.Path("build/gm1000-guarded")
EXTRA={"GM Guarded Search":0,"GM Clock Search":0}
def configs():
    on=p.verify()
    return {"OFF":{**p.OFF,**EXTRA},"LEGACY":{**on,**EXTRA},
            "GUARD_NO_LMR":{**on,**EXTRA,"GM Guarded Search":1,"GM Retry Cap":2,"GM Root LMR Relief":0},
            "GUARD_LMR":{**on,**EXTRA,"GM Guarded Search":1,"GM Retry Cap":2,"GM Root LMR Relief":256},
            "GUARD_NO_RECOVERY":{**on,**EXTRA,"GM Guarded Search":1,"GM Retry Cap":2,"GM Root LMR Relief":0,"GM Retry Recovery":0}}
def setup(e):
    e.configure(p.BASE)
def open_e(x):return chess.engine.SimpleEngine.popen_uci(str(x.resolve()),timeout=30)
def fresh():
    used={p.key(r["fen"]) for r in p.positions()}|{p.key(r["fen"]) for r in suite()}
    used|={p.key(r["fen"]) for r in json.loads((p.P/"championship-openings.json").read_text())["openings"]}
    groups=collections.defaultdict(list)
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as pg:
        gid=0
        while (g:=chess.pgn.read_game(pg)) is not None:
            gid+=1
            if g.errors:continue
            for i,n in enumerate(g.mainline(),1):
                if i%4:continue
                b=n.board();k=p.key(b.fen())
                if k in used or b.is_game_over(claim_draw=True) or b.legal_moves.count()<3:continue
                used.add(k)
                phase="opening" if i<=20 else "endgame" if len(b.piece_map())<=10 else "middlegame"
                groups[phase].append({"fen":b.fen(),"phase":phase,"source_game":gid})
    rng=random.Random(20261203);rows=[]
    for phase in ("opening","middlegame","endgame"):
        rng.shuffle(groups[phase]);seen=set();selected=[]
        for r in groups[phase]:
            if r["source_game"] in seen:continue
            seen.add(r["source_game"]);selected.append(r)
            if len(selected)==40:break
        assert len(selected)==40;rows+=selected
    rng.shuffle(rows);return [dict(r,id=i) for i,r in enumerate(rows)]
def same(a,b):return all(a[k]==b[k] for k in ("move","cp","mate","nodes","depth","pv"))
def preflight():
    p.verify();OUT.mkdir(parents=True,exist_ok=True);rows=fresh();checks=[]
    with open_e(NEW) as new,open_e(p.P/"gm1000-next") as old,open_e(p.P/"upstream-pgo") as sf:
        for e in (new,old,sf):setup(e)
        for r in rows[::10]:
            b=chess.Board(r["fen"])
            new.configure(configs()["OFF"]);old.configure(p.OFF)
            a=p.analyze(new,b,chess.engine.Limit(nodes=40000));c=p.analyze(old,b,chess.engine.Limit(nodes=40000));d=p.analyze(sf,b,chess.engine.Limit(nodes=40000))
            assert same(a,c) and same(c,d),(r["id"],a,c,d)
            new.configure(configs()["LEGACY"]);old.configure(p.verify())
            lim=chess.engine.Limit(time=.25,nodes=40000)
            a=p.analyze(new,b,lim);c=p.analyze(old,b,lim)
            assert same(a,c),(r["id"],a,c)
            # New policy must remain inert in depth/nodes-only modes even with clock option.
            new.configure({**configs()["GUARD_LMR"],"GM Clock Search":1})
            a=p.analyze(new,b,chess.engine.Limit(depth=9))
            new.configure(configs()["OFF"]);c=p.analyze(new,b,chess.engine.Limit(depth=9))
            assert same(a,c),(r["id"],a,c)
            checks.append(r["id"])
    (OUT/"preflight.json").write_text(json.dumps({"equivalence_positions":checks,"new_sha":hashlib.sha256(NEW.read_bytes()).hexdigest(),"positions":rows},indent=2))
    print("Equivalence checks passed:",len(checks),flush=True)
def run(shard):
    rows=fresh()[shard*10:shard*10+10];out=[];OUT.mkdir(parents=True,exist_ok=True)
    with open_e(NEW) as e,open_e(p.P/"upstream-pgo") as teacher:
        setup(e);setup(teacher)
        for r in rows:
            b=chess.Board(r["fen"]);res={}
            for mode in ("nodes","time","clock"):
                lim={"nodes":chess.engine.Limit(time=.25,nodes=40000),"time":chess.engine.Limit(time=.2),
                     "clock":chess.engine.Limit(white_clock=120,black_clock=120,white_inc=1,black_inc=1)}[mode]
                names=list(configs());random.Random(r["id"]+20261203).shuffle(names);res[mode]={}
                for name in names:
                    opts=configs()[name]
                    if mode=="clock" and name.startswith("GUARD"):opts={**opts,"GM Clock Search":1}
                    e.configure(opts);res[mode][name]=p.analyze(e,b,lim)
            moves=sorted({x["move"] for v in res.values() for x in v.values()})
            scores={m:p.analyze(teacher,b,chess.engine.Limit(nodes=1000000),[chess.Move.from_uci(m)]) for m in moves}
            out.append(dict(r,results=res,teacher=scores))
            print("position",r["id"],flush=True)
    (OUT/f"guarded-{shard}.json").write_text(json.dumps(out))
def aggregate(root):
    rows=[r for f in pathlib.Path(root).rglob("guarded-*.json") for r in json.loads(f.read_text())]
    assert sorted(r["id"] for r in rows)==list(range(120));report={}
    for mode in ("nodes","time","clock"):
        valid=[r for r in rows if mode!="nodes" or all(39500<=z["nodes"]<=41000 and z["ms"]<250 for z in r["results"][mode].values())]
        report[mode]={}
        for phase in ("all","opening","middlegame","endgame"):
            rs=[r for r in valid if phase=="all" or r["phase"]==phase]
            common=[r for r in rs if all(r["teacher"][z["move"]]["cp"] is not None for z in r["results"][mode].values())]
            out={}
            for name in configs():
                delta=[r["teacher"][r["results"][mode][name]["move"]]["cp"]-r["teacher"][r["results"][mode]["OFF"]["move"]]["cp"] for r in common]
                # Keep mate outcomes separate, do not hide a lost mate in the cp average.
                def rank(s):
                    if s["mate"] is None:return s["cp"]
                    return 100000-abs(s["mate"]) if s["mate"]>0 else -100000+abs(s["mate"])
                mate_bad=0;mate_good=0
                for r in rs:
                    a=r["teacher"][r["results"][mode][name]["move"]];b=r["teacher"][r["results"][mode]["OFF"]["move"]]
                    if a["mate"] is not None or b["mate"] is not None:
                        mate_bad+=rank(a)<rank(b);mate_good+=rank(a)>rank(b)
                out[name]={"n":len(delta),"mean_delta":statistics.mean(delta) if delta else None,"median_delta":statistics.median(delta) if delta else None,
                           "large_loss":sum(x<=-100 for x in delta),"large_gain":sum(x>=100 for x in delta),"mate_worse":mate_bad,"mate_better":mate_good,
                           "changed":sum(r["results"][mode][name]["move"]!=r["results"][mode]["OFF"]["move"] for r in rs),
                           "median_depth":statistics.median(r["results"][mode][name]["depth"] for r in rs),"median_ms":statistics.median(r["results"][mode][name]["ms"] for r in rs)}
            report[mode][phase]={"valid":len(rs),"common_cp":len(common),"configs":out}
    pathlib.Path("guarded-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--preflight",action="store_true");a.add_argument("--shard",type=int);a.add_argument("--aggregate");x=a.parse_args()
    if x.preflight:preflight()
    elif x.aggregate:aggregate(x.aggregate)
    else:run(x.shard)
