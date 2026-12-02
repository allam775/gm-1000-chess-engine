// Original GM residual inference, GPL-3.0-or-later, same license as Stockfish.
#ifndef GM_RESIDUAL_H
#define GM_RESIDUAL_H
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include "bitboard.h"
#include "position.h"
#include "gm_residual_weights.h"
#if defined(__AVX2__)
#include <immintrin.h>
#endif
namespace Stockfish::GMResidual {
struct Acc {
    int frame=-1;
    std::array<Bitboard,12> previous{};
    alignas(32) std::array<int32_t,64> sum{};
};
// Each worker's cache is independent. Compare against last evaluated board,
// not assumed parent: correct after null moves, undo, skipped evaluations.
inline thread_local std::array<Acc,2> cache;
inline void add(Acc& a,int index,bool plus) {
    const int16_t* w=Weights::embedding[index];
#if defined(__AVX2__)
    for (int i=0;i<64;i+=8) {
        auto v=_mm256_cvtepi16_epi32(_mm_loadu_si128(reinterpret_cast<const __m128i*>(w+i)));
        auto x=_mm256_load_si256(reinterpret_cast<const __m256i*>(a.sum.data()+i));
        x=plus?_mm256_add_epi32(x,v):_mm256_sub_epi32(x,v);
        _mm256_store_si256(reinterpret_cast<__m256i*>(a.sum.data()+i),x);
    }
#else
    for(int i=0;i<64;++i) a.sum[i]+=plus?w[i]:-int(w[i]);
#endif
}
inline const Acc& accumulator(const Position& p,Color c) {
    auto& a=cache[int(c)];
    int k=int(p.square<KING>(c))^(c==BLACK?56:0);
    bool flip=(k&7)>=4; if(flip) k^=7;
    int bucket=4*(k>=32)+(k&7), fr=bucket*2+int(flip);
    if(a.frame!=fr) { a.frame=fr; a.previous.fill(0); a.sum.fill(0); }
    int mask=(c==BLACK?56:0)^(flip?7:0);
    for(int t=0;t<12;++t) {
        Bitboard now=p.pieces(t<6?c:~c,PieceType(t%6+1));
        Bitboard diff=now^a.previous[t];
        while(diff) {
            Square s=pop_lsb(diff);
            int index=1+bucket*768+t*64+(int(s)^mask);
            add(a,index,bool(now&(Bitboard(1)<<int(s))));
        }
        a.previous[t]=now;
    }
    return a;
}
inline float correction(const Position& p,int baseCp) {
    Color c=p.side_to_move();
    alignas(32) float h[136];
    for(int j=0;j<2;++j) {
        const auto& a=accumulator(p,j==0?c:~c);
        for(int i=0;i<64;++i) h[j*64+i]=std::clamp(float(a.sum[i])/256.0f+Weights::bias[i],0.0f,1.0f);
    }
    h[128]=p.can_castle(c==WHITE?WHITE_OO:BLACK_OO);
    h[129]=p.can_castle(c==WHITE?WHITE_OOO:BLACK_OOO);
    h[130]=p.can_castle(c==WHITE?BLACK_OO:WHITE_OO);
    h[131]=p.can_castle(c==WHITE?BLACK_OOO:WHITE_OOO);
    h[132]=p.ep_square()!=SQ_NONE;
    h[133]=float(std::min(p.rule50_count(),100))/100.0f;
    h[134]=float(p.count<ALL_PIECES>())/32.0f;
    float base=float(std::clamp(baseCp,-1500,1500));
    h[135]=base/1000.0f;
    float out=Weights::head2bias[0];
    for(int j=0;j<32;++j) {
        float v=Weights::head0bias[j];
#if defined(__AVX2__)
        __m256 acc=_mm256_setzero_ps();
        for(int i=0;i<136;i+=8)
            acc=_mm256_add_ps(acc,_mm256_mul_ps(_mm256_load_ps(h+i),_mm256_loadu_ps(Weights::head0[j]+i)));
        alignas(32) float lanes[8];_mm256_store_ps(lanes,acc);
        for(float x:lanes)v+=x;
#else
        for(int i=0;i<136;++i)v+=h[i]*Weights::head0[j][i];
#endif
        out+=std::max(0.0f,v)*Weights::head2[j];
    }
    float target=std::clamp(base+400.0f*std::tanh(out*100.0f/400.0f),-1500.0f,1500.0f);
    return target-base;
}
inline bool enabled(const Position& p,int mode) {
    if(!mode||p.is_chess960())return false;
    int n=p.count<ALL_PIECES>();
    return mode==3||(mode==2&&n<=28)||(mode==1&&n<=10);
}
}
#endif
