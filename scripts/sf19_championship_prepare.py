"""Freeze candidate settings and validation suite before any games."""
import argparse,json,pathlib,random
import chess,chess.pgn
from scripts import sf19_skill20_openings as prior
from scripts import sf19_retry_next_preflight as preflight
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--report",required=True)
    args=p.parse_args()
    root=pathlib.Path(args.report)
    report=json.loads(next(root.rglob("report.json")).read_text())
    rows=json.loads(next(root.rglob("positions.json")).read_text())
    assert report["positions"]==72 and report["fixed_depth_equivalence"]==8 and len(rows)==432
    names=("RETRY","ADAPT","RECOVERY","ROOT_LMR","COMBINED")
    groups={n:{r["fen"]:r for r in rows if r["config"]==n} for n in names}
    assert all(len(g)==72 for g in groups.values())
    common=sorted(f for f in groups["RETRY"] if all(abs(g[f]["teacher_cp"])<800 and abs(g[f]["forced_cp"])<800 for g in groups.values()))
    assert len(common)>=24
    stats={}
    for name in names:
        g=groups[name]
        stats[name]={"mean_regret":sum(g[f]["regret"] for f in common)/len(common),
            "large_regret":sum(g[f]["regret"]>=100 for f in common),
            "wall_over_250ms":sum(r["wall_ms"]>250 for r in g.values())}
    base=stats["RETRY"]
    eligible=[n for n in names[1:] if stats[n]["mean_regret"]<base["mean_regret"]
              and stats[n]["large_regret"]<=base["large_regret"]
              and stats[n]["wall_over_250ms"]<=base["wall_over_250ms"]]
    selected=min(eligible,key=lambda n:(stats[n]["mean_regret"],stats[n]["large_regret"],n)) if eligible else "RETRY"
    selection={"name":selected,"options":preflight.CONFIGS[selected],"common_positions":len(common),"stats":stats,
        "candidate_sha256":report["candidate_sha256"],"reference_sha256":report["reference_sha256"],
        "rule":"Lowest common-position mean regret without more large errors or time overruns; otherwise RETRY."}
    build=pathlib.Path("build")
    build.mkdir(exist_ok=True)
    (build/"championship-selection.json").write_text(json.dumps(selection,indent=2))
    print(json.dumps(selection,indent=2))
    prior.main()
    seen={prior.canonical(chess.Board(x["fen"])) for x in preflight.suite()}
    for path in (pathlib.Path("data/v11_audit_openings.json"),build/"derived-openings.json",build/"all-skills-openings.json",build/"skill20-openings.json"):
        seen.update(prior.canonical(chess.Board(x["fen"])) for x in json.loads(path.read_text())["openings"])
    rng=random.Random(20261201)
    games=[]
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as stream:
        gid=0
        while True:
            game=chess.pgn.read_game(stream)
            if game is None:break
            gid+=1
            if game.errors:continue
            candidates=[]
            for ply,node in enumerate(game.mainline(),1):
                if ply<8 or ply>24 or ply%2:continue
                b=node.board()
                if b.is_check() or b.is_game_over() or b.legal_moves.count()<2:continue
                candidates.append(b.fen())
            rng.shuffle(candidates)
            games.append((gid,candidates))
    rng.shuffle(games)
    out=[]
    while len(out)<500:
        before=len(out)
        for gid,positions in games:
            while positions:
                fen=positions.pop()
                k=prior.canonical(chess.Board(fen))
                if k in seen:continue
                seen.add(k)
                out.append({"id":len(out),"fen":fen,"source_game":gid})
                break
            if len(out)==500:break
        if len(out)==before:raise RuntimeError("Insufficient unique FENs")
    (build/"championship-openings.json").write_text(json.dumps({"openings":out},indent=2))
    print("Frozen",len(out),"openings from",len({r["source_game"] for r in out}),"source games")
if __name__=="__main__":main()
