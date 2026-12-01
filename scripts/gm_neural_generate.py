"""Generate 100k targeted teacher-labeled positions across disjoint source-game shards."""
import argparse,collections,hashlib,json,pathlib,random,re,subprocess,os,time
import chess,chess.engine,chess.pgn
from scripts import sf19_personality_audit as p
OUT=pathlib.Path("reports/neural-data")
ENGINE=p.P/"upstream-pgo"
TARGET=5000
def sha(f):return hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest()
class Static:
    def __init__(self):
        self.proc=subprocess.Popen([str(ENGINE.resolve())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
        self.command("uci","uciok")
        self.command("setoption name Threads value 1\nsetoption name Hash value 16\nisready","readyok")
    def command(self,commands,end):
        self.proc.stdin.write(commands+"\n");self.proc.stdin.flush();lines=[]
        while True:
            line=self.proc.stdout.readline()
            if not line:raise RuntimeError("Static engine terminated")
            line=line.strip()
            if line==end:return lines
            lines.append(line)
    def evaluate(self,b):
        assert not b.is_check()
        lines=self.command("position fen "+b.fen()+"\neval\nisready","readyok")
        matches=[re.search(r"Final evaluation\s+([+-]?\d+(?:\.\d+)?)\s+\(white side\)",x) for x in lines]
        values=[m for m in matches if m]
        assert len(values)==1,lines[-10:]
        v=round(float(values[0].group(1))*100)
        return v if b.turn==chess.WHITE else -v
    def close(self):
        try:self.proc.stdin.write("quit\n");self.proc.stdin.flush();self.proc.wait(timeout=10)
        finally:
            if self.proc.poll() is None:self.proc.kill()
def sources():
    rows=[]
    with pathlib.Path("data/stockfish19_skill20_400_games.pgn").open() as pg:
        gid=0
        while (game:=chess.pgn.read_game(pg)) is not None:
            gid+=1
            if game.errors:continue
            fens=[]
            for i,node in enumerate(game.mainline(),1):
                b=node.board()
                if 8<=i<=22 and not b.is_game_over(claim_draw=True) and not b.is_check():fens.append(b.fen())
            if fens:rows.append((gid,fens))
    random.Random(20261207).shuffle(rows);assert len(rows)>=200
    return rows
def canonical(b):
    if not b.turn:b=b.mirror()
    return " ".join(b.fen().split()[:4])
def generate(shard):
    assert 0<=shard<20
    assert sha(ENGINE)==p.HASHES["upstream-pgo"]
    pool=sources()[shard::20];assert pool
    rng=random.Random(2026120700+shard);seen=set();rows=[];game_id=0;start=time.monotonic()
    OUT.mkdir(parents=True,exist_ok=True);static=Static()
    try:
        with chess.engine.SimpleEngine.popen_uci(str(ENGINE.resolve()),timeout=30) as e:
            e.configure(p.BASE)
            while len(rows)<TARGET:
                gid,fens=pool[game_id%len(pool)];b=chess.Board(rng.choice(fens));game_id+=1
                first=len(rows);marker=object()
                # Diversify with one random legal move among three shallow candidates.
                if not b.is_game_over(claim_draw=True):
                    info=e.analyse(b,chess.engine.Limit(nodes=3000),multipv=min(3,b.legal_moves.count()),game=marker)
                    b.push(rng.choice(info)["pv"][0])
                for ply in range(160):
                    if len(rows)>=TARGET or b.is_game_over(claim_draw=True):break
                    info=e.analyse(b,chess.engine.Limit(nodes=20000),game=marker)
                    move=info["pv"][0];assert move in b.legal_moves
                    score=info["score"].pov(b.turn);cp=score.score();k=canonical(b)
                    if cp is not None and not b.is_check() and k not in seen:
                        base=static.evaluate(b);seen.add(k)
                        rows.append({"fen":b.fen(),"source_game":gid,"game":f"{shard}:{game_id}","static_cp":base,"target_cp":cp,"nodes":info["nodes"],"depth":info["depth"]})
                    # Occasionally vary between best and shallow alternatives.
                    if ply<12 and rng.random()<.10 and b.legal_moves.count()>1:
                        candidates=e.analyse(b,chess.engine.Limit(nodes=3000),multipv=min(3,b.legal_moves.count()),game=marker)
                        move=rng.choice(candidates)["pv"][0]
                    b.push(move)
                outcome=b.outcome(claim_draw=True)
                for row in rows[first:]:row["game_result"]=outcome.result() if outcome else "*"
                if game_id%10==0:print("shard",shard,"positions",len(rows),"games",game_id,flush=True)
                assert game_id<10000,"Generation stalled"
    finally:static.close()
    assert len(rows)==TARGET
    f=OUT/f"data-{shard}.json";f.write_text(json.dumps({"shard":shard,"engine_sha256":sha(ENGINE),"source_ids":[x[0] for x in pool],"rows":rows,"elapsed_s":time.monotonic()-start}))
    print(json.dumps({"shard":shard,"positions":len(rows),"games":game_id,"sha256":sha(f)},indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--shard",type=int,required=True);generate(a.parse_args().shard)
