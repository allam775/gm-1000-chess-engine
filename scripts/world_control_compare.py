"""Pair control with the exact prior GM1000 opponent/opening/color records."""
import collections,json,pathlib,random,statistics
import chess,chess.pgn
from scripts import world_stockfish_control as ctl
from scripts import world_championship as gm

def read(root,module,player):
    data={};prov={}
    for path in pathlib.Path(root).rglob("provenance.json"):
        p=json.loads(path.read_text());kind=p["opponent"]
        if kind not in ctl.NAMES:continue
        assert p["candidate_sha256"]==module.CANDIDATE_HASH
        assert p["opening_sha256"]==ctl.OPENING_HASH and p["movetime_seconds"]==0.2
        assert len(p["cpu_affinity"])==1
        assert module.sha(path.with_name("games.pgn"))==p["pgn_sha256"]
        key=(kind,p["shard"]);assert key not in prov;prov[key]=p
        rows=json.loads(path.with_name("results.json").read_text());assert len(rows)==40
        with path.with_name("games.pgn").open() as pg:
            for row in rows:
                g=chess.pgn.read_game(pg);assert g and not g.errors
                o=g.end().board().outcome(claim_draw=True);actual=o.result() if o else "*"
                assert actual==row["result"]==g.headers["Result"]
                white=row["color"]=="white"
                assert g.headers["White" if white else "Black"]==player
                assert g.headers["Black" if white else "White"]==ctl.NAMES[kind]
                assert row["opening"]//20==p["shard"]
                win="1-0" if white else "0-1";loss="0-1" if white else "1-0"
                expected="win" if actual==win else "loss" if actual==loss else "draw" if actual=="1/2-1/2" else "incomplete"
                assert expected==row["classification"] and expected!="incomplete"
                assert g.board().fen()==chess.Board(openings[row["opening"]]["fen"]).fen()
                k=(kind,row["opening"],row["color"]);assert k not in data
                data[k]=row
            assert chess.pgn.read_game(pg) is None
    return data,prov
_,_,ops=ctl.load();openings={x["id"]:x for x in ops}
a,pa=read("original-world",gm,"GM1000-COMBINED")
b,pb=read("collected-control",ctl,"Stockfish19-Original")
assert len(a)==len(b)==5000 and set(a)==set(b)
assert set(pa)==set(pb)
for k in pa:
    for field in ("opponent_sha256","weights_sha256","opening_sha256","movetime_seconds"):
        assert pa[k][field]==pb[k][field],(k,field)
    norm=lambda d:{x:y for x,y in d.items() if x!="WeightsFile"}
    assert norm(pa[k]["opponent_options"])==norm(pb[k]["opponent_options"])
score={"win":1,"draw":0.5,"loss":0}
report={"paired_games":len(a),"opponents":{},"limitations":["Identical opponent binaries/weights/openings/options; runners and CPU models may differ.","Same nominal 200ms movetime, engines can finish early; not strict time forfeits.","Lc0 CPU BLAS only. No GPU strength claim.","Confidence intervals clustered by original source game, unadjusted for multiple comparisons."]}
for kind in ctl.NAMES:
    keys=[k for k in a if k[0]==kind]
    blocks=collections.defaultdict(list)
    for k in keys:blocks[openings[k[1]]["source_game"]].append((score[a[k]["classification"]],score[b[k]["classification"]]))
    v=[(sum(x for x,y in g),sum(y for x,y in g),len(g)) for g in blocks.values()]
    rng=random.Random(20261201);samples=[]
    for _ in range(10000):
        sample=rng.choices(v,k=len(v))
        samples.append(sum(x-y for x,y,n in sample)/sum(n for x,y,n in sample))
    samples.sort()
    def metrics(data):
        rows=[data[k] for k in keys];c=collections.Counter(r["classification"] for r in rows)
        own=[m["ms"] for r in rows for m in r["timing"] if m["side"]=="own"]
        opp=[m["ms"] for r in rows for m in r["timing"] if m["side"]=="opponent"]
        return {"wins":c["win"],"draws":c["draw"],"losses":c["loss"],"score":(c["win"]+0.5*c["draw"])/len(rows),
                "own_median_ms":statistics.median(own),"opponent_median_ms":statistics.median(opp)}
    ga=metrics(a);sf=metrics(b)
    report["opponents"][kind]={"gm1000":ga,"stockfish":sf,"gm_minus_stockfish":ga["score"]-sf["score"],
        "paired_delta_ci95":[samples[250],samples[9749]],"source_game_clusters":len(v)}
pathlib.Path("world-control-comparison.json").write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
