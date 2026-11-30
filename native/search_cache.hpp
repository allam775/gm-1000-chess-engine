// GM1000 independently implemented bounded clustered cache.
// Store full board and reversible-history keys. Never reuse a score across
// different contexts, even when its move is useful for ordering.
#pragma once
#include <array>
#include <algorithm>
#include <cstdint>
#include <vector>
#include "chess.hpp"
namespace gm12 {
struct CacheRecord {
    uint64_t key=0;
    uint64_t context=0;
    int32_t score=0;
    int16_t depth=-1;
    uint8_t flag=0;
    uint8_t generation=0;
    chess::Move move{};
};
class SearchCache {
    static constexpr size_t Ways=4;
    struct Bucket { std::array<CacheRecord,Ways> records{}; };
    std::vector<Bucket> buckets;
    uint8_t generation=0;
    Bucket& bucket(uint64_t key) {
        return buckets[key & (buckets.size()-1)];
    }
    const Bucket& bucket(uint64_t key) const {
        return buckets[key & (buckets.size()-1)];
    }
    int merit(const CacheRecord& e) const {
        const int age=static_cast<uint8_t>(generation-e.generation);
        return e.depth*4 + (e.flag==0?3:0)-std::min(age,63)*6;
    }
public:
    explicit SearchCache(size_t requested=1<<18) {
        size_t n=1;
        while(n<requested/Ways) n*=2;
        buckets.resize(n);
    }
    void clear() {
        std::fill(buckets.begin(),buckets.end(),Bucket{});
        generation=0;
    }
    void next_search() { ++generation; }
    struct Probe {
        CacheRecord bound{};
        chess::Move hint{};
    };
    Probe probe(uint64_t key,uint64_t context) {
        Probe result;
        int best=-32768;
        for(auto& e:bucket(key).records) {
            if(e.depth<0 || e.key!=key) continue;
            const int m=merit(e);
            if(m>best && e.move.move()!=chess::Move::NO_MOVE) {
                best=m;
                result.hint=e.move;
            }
            if(e.context==context) {
                if(e.depth>result.bound.depth) result.bound=e;
                e.generation=generation;
            }
        }
        if(result.bound.depth>=0 && result.bound.move.move()!=chess::Move::NO_MOVE)
            result.hint=result.bound.move;
        return result;
    }
    void store(CacheRecord incoming) {
        auto& records=bucket(incoming.key).records;
        CacheRecord* empty=nullptr;
        CacheRecord* victim=&records[0];
        for(auto& e:records) {
            if(e.depth<0) { if(!empty) empty=&e; continue; }
            if(e.key==incoming.key && e.context==incoming.context) {
                if(incoming.depth>=e.depth ||
                   (incoming.flag==0 && e.flag!=0 && incoming.depth+2>=e.depth)) {
                    incoming.generation=generation;
                    e=incoming;
                } else {
                    e.generation=generation;
                    if(e.move.move()==chess::Move::NO_MOVE) e.move=incoming.move;
                }
                return;
            }
            if(merit(e)<merit(*victim)) victim=&e;
        }
        incoming.generation=generation;
        *(empty?empty:victim)=incoming;
    }
};
class QuietHistory {
    static constexpr int limit=8192;
    std::array<std::array<std::array<int,64>,64>,2> scores{};
public:
    void clear() { scores={}; }
    int get(chess::Color c,chess::Move m) const {
        return scores[c==chess::Color::WHITE?0:1][m.from().index()][m.to().index()];
    }
    void learn(chess::Color c,chess::Move m,int signed_bonus) {
        auto& x=scores[c==chess::Color::WHITE?0:1][m.from().index()][m.to().index()];
        // A bounded step toward a signed target; strong existing evidence
        // naturally reduces the update. Negative evidence can undo saturation.
        const int step=std::min(1024,std::abs(signed_bonus));
        const int target=signed_bonus>=0?limit:-limit;
        x=std::clamp(x+(target-x)*step/limit,-limit,limit);
    }
};
} // namespace gm12
