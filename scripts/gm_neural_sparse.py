"""Sparse king-conditioned features, shared two-perspective incremental accumulator."""
import chess,numpy as np
FEATURES=6145
MAX_PIECES=32
HIDDEN=64
AUX=7
def frame(b,c):
    k=b.king(c);assert k is not None
    k=k if c else k^56;flip=chess.square_file(k)>=4;k=k^7 if flip else k
    return 4*int(chess.square_rank(k)>=4)+chess.square_file(k),flip
def ids(b,c):
    bucket,flip=frame(b,c);out=[]
    for sq,p in b.piece_map().items():
        s=sq if c else sq^56;s=s^7 if flip else s
        out.append(1+bucket*768+((0 if p.color==c else 6)+p.piece_type-1)*64+s)
    return sorted(out)
def features(b):
    a=np.zeros((2,MAX_PIECES),np.int32)
    for j,c in enumerate((b.turn,not b.turn)):
        z=ids(b,c);assert len(z)<=32;a[j,:len(z)]=z
    c=b.turn
    aux=np.array([b.has_kingside_castling_rights(c),b.has_queenside_castling_rights(c),b.has_kingside_castling_rights(not c),b.has_queenside_castling_rights(not c),b.ep_square is not None,min(b.halfmove_clock,100)/100,len(b.piece_map())/32],np.float32)
    return a,aux
def material(b):
    v=(0,100,320,330,500,900,0)
    return sum(v[x.piece_type]*(1 if x.color==b.turn else -1) for x in b.piece_map().values())
def update(a,b,c,acc,w):
    if frame(a,c)!=frame(b,c):return w[ids(b,c)].sum(axis=0,dtype=np.int32),True
    x=set(ids(a,c));y=set(ids(b,c));z=acc.copy()
    for i in x-y:z-=w[i]
    for i in y-x:z+=w[i]
    return z,False
