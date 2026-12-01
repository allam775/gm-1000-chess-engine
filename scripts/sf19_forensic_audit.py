"""Existing-game paired analysis and decision error tails, without training or promotion."""
import collections,json,pathlib,random,statistics
import chess,chess.pgn
from scripts import world_control_compare as cmp
score=cmp.score
def bootstrap(keys,fn):
    blocks=collections.defaultdict(list)
    for k in keys:blocks[cmp.openings[k[1]]["source_game"]].append(fn(k))
    v=[(sum(x),len(x)) for x in blocks.values()]
    rng=random.Random(20261202);samples=[]
    for _ in range(10000):
        draw=rng.choices(v,k=len(v));samples.append(sum(x for x,n in draw)/sum(n for x,n in draw))
    samples.sort()
    return {"mean":sum(x for x,n in v)/sum(n for x,n in v),"ci95":[samples[250],samples[9749]],"clusters":len(v)}
report={"pairs":len(cmp.a),"paired_outcomes":{},"decision_tails":{},"limitations":["Matched opening and color; paths diverge in actual games, no causal attribution of an individual result.","Bootstrap clustered by source game, not independent per-game trials.","Finite same-family teacher and material proxies are not proof of chess style.","All analysis is retrospective, no promotion."]}
groups={"all":list(cmp.a),**{k:[x for x in cmp.a if x[0]==k] for k in cmp.ctl.NAMES}}
for label,keys in groups.items():
    mat=collections.Counter((cmp.a[k]["classification"],cmp.b[k]["classification"]) for k in keys)
    report["paired_outcomes"][label]={"n":len(keys),"matrix_gm_sf":{f"{a}/{b}":n for (a,b),n in sorted(mat.items())},
        "score_delta":bootstrap(keys,lambda k:score[cmp.a[k]["classification"]]-score[cmp.b[k]["classification"]]),
        "win_delta":bootstrap(keys,lambda k:int(cmp.a[k]["classification"]=="win")-int(cmp.b[k]["classification"]=="win")),
        "loss_delta":bootstrap(keys,lambda k:int(cmp.a[k]["classification"]=="loss")-int(cmp.b[k]["classification"]=="loss")),
        "decisive_delta":bootstrap(keys,lambda k:int(cmp.a[k]["classification"]!="draw")-int(cmp.b[k]["classification"]!="draw"))}
rows=[x for p in pathlib.Path("personality-raw").rglob("shard-*.json") for x in json.loads(p.read_text())]
assert sorted(x["id"] for x in rows)==list(range(240))
for mode in ("fixed_nodes","fixed_time"):
    vals=[];mates=[]
    for row in rows:
        rs=row["results"][mode]
        if mode=="fixed_nodes" and not all(39500<=x["nodes"]<=41000 and x["ms"]<250 for v in rs.values() for x in v):continue
        if not all(v[0]["move"]==v[1]["move"] for v in rs.values()):continue
        a,b=rs["on"][0],rs["off"][0]
        if a["move"]==b["move"]:continue
        x,y=row["teacher"][a["move"]],row["teacher"][b["move"]]
        d={"id":row["id"],"fen":row["fen"],"phase":row["phase"],"on":a,"off":b,"teacher_on":x,"teacher_off":y}
        if x["cp"] is None or y["cp"] is None:mates.append(d);continue
        vals.append(dict(d,delta=x["cp"]-y["cp"]))
    vals.sort(key=lambda x:x["delta"])
    report["decision_tails"][mode]={"n":len(vals),"mate_cases":mates,"mean":statistics.mean(x["delta"] for x in vals),"median":statistics.median(x["delta"] for x in vals),
        "loss_ge_50":sum(x["delta"]<=-50 for x in vals),"loss_ge_100":sum(x["delta"]<=-100 for x in vals),
        "gain_ge_50":sum(x["delta"]>=50 for x in vals),"gain_ge_100":sum(x["delta"]>=100 for x in vals),"worst":vals[:10],"best":vals[-10:]}
def style(root):
    totals=collections.defaultdict(collections.Counter)
    for p in pathlib.Path(root).rglob("provenance.json"):
        pr=json.loads(p.read_text());kind=pr["opponent"]
        if kind not in cmp.ctl.NAMES:continue
        rows=json.loads(p.with_name("results.json").read_text())
        with p.with_name("games.pgn").open() as pg:
            for row in rows:
                g=chess.pgn.read_game(pg);b=g.board();own=row["color"]=="white"
                for m in g.mainline_moves():
                    if b.turn==own:
                        phase="opening" if b.fullmove_number<=10 else "endgame" if len(b.piece_map())<=10 else "middlegame"
                        for key in ("all",kind,phase):
                            c=totals[key];c["moves"]+=1;c["checks"]+=b.gives_check(m);c["captures"]+=b.is_capture(m)
                            if b.is_capture(m):
                                victim=b.piece_at(m.to_square);attacker=b.piece_at(m.from_square)
                                pv={1:1,2:3,3:3,4:5,5:9,6:0}
                                if victim and attacker and pv[attacker.piece_type]>pv[victim.piece_type]:
                                    c["higher_value_capture"]+=1
                    b.push(m)
    return {k:dict(v) for k,v in totals.items()}
report["style_proxies"]={"gm":style("original-world"),"sf":style("collected-control")}
pathlib.Path("forensic-final.json").write_text(json.dumps(report,indent=2))
# Concise log, full FEN/PV and raw tail cases in artifact.
print(json.dumps({**report,"decision_tails":{k:{x:y for x,y in v.items() if x not in ("worst","best","mate_cases")} | {"mate_count":len(v["mate_cases"]),"worst_cases":[{"id":x["id"],"phase":x["phase"],"delta":x["delta"],"fen":x["fen"],"on":x["on"]["move"],"off":x["off"]["move"]} for x in v["worst"][:5]]} for k,v in report["decision_tails"].items()}},indent=2))
