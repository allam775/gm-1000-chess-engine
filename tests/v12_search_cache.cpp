#include <cassert>
#include "search_cache.hpp"
using namespace gm12;
int main() {
    SearchCache cache(4); // Force all positions into a single bucket.
    for(int i=1;i<=4;++i) {
        CacheRecord e;
        e.key=i; e.context=100+i; e.depth=i; e.score=10*i;
        cache.store(e);
    }
    for(int i=1;i<=4;++i) {
        assert(cache.probe(i,100+i).bound.score==10*i);
        assert(cache.probe(i,999).bound.depth==-1);
    }
    CacheRecord e;
    e.key=1; e.context=101; e.depth=0; e.score=999;
    cache.store(e);
    assert(cache.probe(1,101).bound.score==10);
    e.key=5; e.context=105; e.depth=10; e.score=50;
    cache.store(e);
    assert(cache.probe(5,105).bound.score==50);
    assert(cache.probe(4,104).bound.score==40);
    cache.clear();
    assert(cache.probe(5,105).bound.depth==-1);
    QuietHistory history;
    chess::Board board;
    auto m=chess::uci::uciToMove(board,"e2e4");
    for(int i=0;i<100;++i) history.learn(chess::Color::WHITE,m,1024);
    assert(history.get(chess::Color::WHITE,m)>7000);
    assert(history.get(chess::Color::BLACK,m)==0);
    for(int i=0;i<100;++i) history.learn(chess::Color::WHITE,m,-1024);
    assert(history.get(chess::Color::WHITE,m)<-7000);
    history.clear();
    assert(history.get(chess::Color::WHITE,m)==0);
}
