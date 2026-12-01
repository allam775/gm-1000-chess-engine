"""Causal search-personality audit: frozen binary, flags on/off, repeated matched budgets."""
import argparse,collections,hashlib,json,pathlib,random,statistics,time
import chess,chess.engine,chess.pgn
from scripts.sf19_retry_next_preflight import suite as old_suite
P=pathlib.Path("build/frozen")
OUT=pathlib.Path("reports/personality")
HASHES={"gm1000-next":"7e25335bbdb3ed829d441e9cc5912c4e0c7c0c825d0836bc4593dbd855757afb",
"upstream-pgo":"50ab7893614c670aa422a6adbc88857bb6eb8f06e36f4d93fac97387912f59b8",
"championship-selection.json":"3549b1c4343b4a1456c07c1ef3541d10cd0f5448465b32cec9116f50ccdc5c8b",
"championship-openings.json":"f4fb405691cb971e14a1f4b5f2d81fed738345e4088b43f838cc25ca76a7cd9e"}
BASE={"Threads":1,"Hash":16,"Skill Level":20,"UCI_LimitStrength":False}
OFF={"GM Draw Margin":0,"GM Root Lines":1,"GM Aspiration Extra":0,"GM Retry Cap":0,"GM Adaptive Window":0,"GM Retry Recovery":0,"GM Root LMR Relief":0}
def verify():
    for f,h in HASHES.items():assert hashlib.sha256((P/f).read_bytes()).hexdigest()==h,f
    sel=json.loads((P/"championship-selection.json").read_text())
    assert sel["name"]=="COMBINED"
    return {**OFF,**sel["options"]}
def key(fen):return " ".join(fen.split()[:4])
def positions():
    frozen=json.loads((P/"championship-openings.json").read_text())["openings"]
    used={key(x["fen"]) for x in frozen}|{key(x["fen"]) for x in old_suite()}
    groups=collections.defaultdict(list)
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as pg:
        game_id=0
        while (g:=chess.pgn.read_game(pg)) is not None:
            game_id+=1
            if g.errors:continue
            for i,n in enumerate(g.mainline(),1):
                if i%5:continue
                b=n.board()
                if b.is_game_over(claim_draw=True) or b.is_check() or b.legal_moves.count()<3:continue
                phase="opening" if i<=20 else "endgame" if len(b.piece_map())<=10 else "middlegame"
                k=key(b.fen())
                if k in used:continue
                used.add(k);groups[phase].append({"fen":b.fen(),"phase":phase,"source_game":game_id})
    rng=random.Random(20261202);selected=[]
    for phase in ("opening","middlegame","endgame"):
        rng.shuffle(groups[phase]);seen=set();rows=[]
        for r in groups[phase]:
            if r["source_game"] in seen:continue
            seen.add(r["source_game"]);rows.append(r)
            if len(rows)==80:break
        assert len(rows)==80,(phase,len(rows));selected.extend(rows)
    rng.shuffle(selected)
    return [dict(r,id=i) for i,r in enumerate(selected)]
def analyze(e,b,limit,forced=None):
    # Reset TT and history via distinct game identity and explicit Clear Hash.
    e.configure({"Clear Hash":None})
    start=time.monotonic()
    info=e.analyse(b,limit,game=object(),root_moves=forced)
    ms=(time.monotonic()-start)*1000
    pv=info["pv"];m=pv[0];assert m in b.legal_moves
    sc=info["score"].pov(b.turn)
    return {"move":m.uci(),"pv":[x.uci() for x in pv[:8]],"cp":sc.score(),"mate":sc.mate(),"nodes":info["nodes"],"depth":info["depth"],"ms":ms,
            "check":b.gives_check(m),"capture":b.is_capture(m),"promotion":bool(m.promotion)}
def run(shard):
    on=verify();rows=positions()[shard*20:shard*20+20];res=[]
    OUT.mkdir(parents=True,exist_ok=True)
    with chess.engine.SimpleEngine.popen_uci(str((P/"gm1000-next").resolve()),timeout=20) as gm,chess.engine.SimpleEngine.popen_uci(str((P/"upstream-pgo").resolve()),timeout=20) as sf:
        gm.configure(BASE);sf.configure(BASE)
        assert gm.id["name"].startswith("GM-1000") and sf.id["name"].startswith("Stockfish 19")
        for r in rows:
            b=chess.Board(r["fen"]);out={"fixed_nodes":{},"fixed_time":{}}
            for mode in out:
                lim=chess.engine.Limit(time=.25,nodes=40000) if mode=="fixed_nodes" else chess.engine.Limit(time=.2)
                configs=["off","on","sf"];k=r["id"]%3;configs=configs[k:]+configs[:k]
                for rep in range(2):
                    for name in configs if rep==0 else reversed(configs):
                        e=sf if name=="sf" else gm
                        if name!="sf":e.configure(on if name=="on" else OFF)
                        out[mode].setdefault(name,[]).append(analyze(e,b,lim))
            # Same teacher evaluates all different selected moves independently.
            moves=sorted({z["move"] for v in out.values() for a in v.values() for z in a})
            teacher={}
            if len(moves)>1:
                for m in moves:
                    teacher[m]=analyze(sf,b,chess.engine.Limit(nodes=500000),[chess.Move.from_uci(m)])
            res.append(dict(r,results=out,teacher=teacher))
            print("position",r["id"],"node decisions",{k:[x["move"] for x in v] for k,v in out["fixed_nodes"].items()},flush=True)
    (OUT/f"shard-{shard}.json").write_text(json.dumps(res))
def aggregate(root):
    verify();rows=[r for p in pathlib.Path(root).rglob("shard-*.json") for r in json.loads(p.read_text())]
    expected=positions();assert sorted(r["id"] for r in rows)==list(range(240))
    assert all(r["fen"]==expected[r["id"]]["fen"] for r in rows)
    report={"positions":240,"modes":{},"limitations":["Source games reused, exact prior opening and development FENs excluded; not independent games.","Node test combines 250ms and 40k node limits; only completed node-budget searches included.","Check/capture rates are narrow proxies, not proof of aggression.","Teacher uses same Stockfish evaluation; forced 500k searches approximate and can disagree."]}
    for mode in ("fixed_nodes","fixed_time"):
        valid=[r for r in rows if mode!="fixed_nodes" or all(39500<=x["nodes"]<=41000 and x["ms"]<250 for v in r["results"][mode].values() for x in v)]
        groups={"all":valid,**{p:[r for r in valid if r["phase"]==p] for p in ("opening","middlegame","endgame")}}
        result={}
        for phase,rs in groups.items():
            stable=[r for r in rs if all(v[0]["move"]==v[1]["move"] for v in r["results"][mode].values())]
            def diff(r,a,b):return r["results"][mode][a][0]["move"]!=r["results"][mode][b][0]["move"]
            def counts(name):
                a=[x for r in rs for x in r["results"][mode][name]]
                return {"checks":sum(x["check"] for x in a),"captures":sum(x["capture"] for x in a),"decisions":len(a),"median_nodes":statistics.median(x["nodes"] for x in a) if a else None,"median_depth":statistics.median(x["depth"] for x in a) if a else None}
            d=[]
            for r in stable:
                if not diff(r,"on","off"):continue
                m=r["results"][mode];a=r["teacher"][m["on"][0]["move"]]["cp"];b=r["teacher"][m["off"][0]["move"]]["cp"]
                if a is not None and b is not None:d.append(a-b)
            result[phase]={"valid_positions":len(rs),"repeat_stable_all":len(stable),"repeat_disagree":{n:sum(r["results"][mode][n][0]["move"]!=r["results"][mode][n][1]["move"] for r in rs) for n in ("on","off","sf")},"on_off_different_first":sum(diff(r,"on","off") for r in rs),"off_sf_different_first":sum(diff(r,"off","sf") for r in rs),"stable_on_off_different":sum(diff(r,"on","off") for r in stable),"stable_on_sf_different":sum(diff(r,"on","sf") for r in stable),"stable_off_sf_different":sum(diff(r,"off","sf") for r in stable),"metrics":{n:counts(n) for n in ("on","off","sf")},"teacher_cp_delta_on_minus_off":{"samples":len(d),"mean":statistics.mean(d) if d else None,"better":sum(x>0 for x in d),"worse":sum(x<0 for x in d),"equal":sum(x==0 for x in d)}}
        report["modes"][mode]=result
    pathlib.Path("personality-final.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--shard",type=int);p.add_argument("--aggregate");a=p.parse_args()
    if a.aggregate:aggregate(a.aggregate)
    else:run(a.shard)
