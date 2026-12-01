"""Deep labels, deterministic disjoint source shards and recoverable gzip members."""
import argparse,collections,gzip,json,pathlib,random,time
import chess,chess.engine
from scripts import sf19_personality_audit as p
from scripts.gm_neural_generate import Static,sources,canonical,sha
OUT=pathlib.Path("reports/million-data")
ENGINE=p.P/"upstream-pgo"
TARGET=10000
LABEL_NODES=200000
def groups():
    old=sources()
    splits=[[x for i,x in enumerate(old) if i%20 in r] for r in (range(16),range(16,18),range(18,20))]
    result=[]
    for a,n in zip(splits,(80,10,10)):
        assert len(a)>=n
        result.extend([a[i::n] for i in range(n)])
    assert len(result)==100 and sum(len(a) for a in result)==len({x[0] for a in result for x in a})
    return result
def split(i):return "train" if i<80 else "validation" if i<90 else "test"
def phase(b):return "endgame" if len(b.piece_map())<=10 else "opening" if b.fullmove_number<=12 else "middlegame"
def generate(shard,count,label_nodes,smoke):
    assert 0<=shard<100 and sha(ENGINE)==p.HASHES["upstream-pgo"]
    assert smoke or (count==TARGET and label_nodes==LABEL_NODES)
    pool=groups()[shard];rng=random.Random(202612170000+shard);seen=set();game_id=0;start=time.monotonic()
    OUT.mkdir(parents=True,exist_ok=True);path=OUT/f"data-{shard:03d}.jsonl.gz";meta=OUT/f"meta-{shard:03d}.json"
    if meta.exists():meta.unlink()
    n=0;actual_nodes=0;phases=collections.Counter();static=Static()
    def checkpoint():
        s={"shard":shard,"split":split(shard),"count":n,"target":count,"label_budget":label_nodes,"actual_label_nodes":actual_nodes,"games":game_id,"phases":dict(phases),"elapsed_s":time.monotonic()-start,"source_ids":[x[0] for x in pool],"teacher_sha256":sha(ENGINE),"smoke":smoke}
        (OUT/f"progress-{shard:03d}.json").write_text(json.dumps(s));return s
    try:
        with chess.engine.SimpleEngine.popen_uci(str(ENGINE.resolve()),timeout=60) as play,chess.engine.SimpleEngine.popen_uci(str(ENGINE.resolve()),timeout=60) as teacher,path.open("wb") as raw:
            for e in (play,teacher):e.configure(p.BASE)
            while n<count:
                gid,fens=pool[game_id%len(pool)];b=chess.Board(rng.choice(fens));game_id+=1;marker=object();rows=[]
                for _ in range(rng.randint(1,3)):
                    if b.is_game_over(claim_draw=True):break
                    a=play.analyse(b,chess.engine.Limit(nodes=4000),multipv=min(4,b.legal_moves.count()),game=marker)
                    b.push(rng.choice(a)["pv"][0])
                for ply in range(180):
                    if b.is_game_over(claim_draw=True):break
                    a=play.analyse(b,chess.engine.Limit(nodes=20000),game=marker);move=a["pv"][0];assert move in b.legal_moves
                    k=canonical(b);ph=phase(b)
                    if not b.is_check() and k not in seen and (ply%2==0 or ph=="endgame") and n+len(rows)<count:
                        pos=chess.Board(b.fen());teacher.configure({"Clear Hash":None})
                        info=teacher.analyse(pos,chess.engine.Limit(nodes=label_nodes),game=object());cp=info["score"].pov(pos.turn).score()
                        if cp is not None:
                            base=static.evaluate(pos);seen.add(k);actual_nodes+=info["nodes"];phases[ph]+=1
                            rows.append({"fen":pos.fen(),"source_game":gid,"game":f"{shard}:{game_id}","phase":ph,"static_cp":base,"target_cp":cp,"nodes":info["nodes"],"depth":info["depth"]})
                    if ply<20 and rng.random()<.12 and b.legal_moves.count()>1:
                        a=play.analyse(b,chess.engine.Limit(nodes=4000),multipv=min(4,b.legal_moves.count()),game=marker);move=rng.choice(a)["pv"][0]
                    b.push(move)
                o=b.outcome(claim_draw=True)
                if rows:
                    payload=b"".join((json.dumps(dict(r,game_result=o.result() if o else "*"),separators=(",",":"))+"\n").encode() for r in rows)
                    raw.write(gzip.compress(payload,compresslevel=3,mtime=0));raw.flush();n+=len(rows)
                if game_id%10==0 or n==count:checkpoint();print("shard",shard,"positions",n,"/",count,"games",game_id,flush=True)
                assert game_id<30000
    finally:static.close()
    assert n==count
    s=checkpoint();s["data_sha256"]=sha(path);meta.write_text(json.dumps(s,indent=2));print(json.dumps(s,indent=2))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--shard",type=int,required=True);a.add_argument("--count",type=int,default=TARGET);a.add_argument("--label-nodes",type=int,default=LABEL_NODES);a.add_argument("--smoke",action="store_true");x=a.parse_args();generate(x.shard,x.count,x.label_nodes,x.smoke)
